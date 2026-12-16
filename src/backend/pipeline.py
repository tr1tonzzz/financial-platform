"""Bảng SSC tới PostgreSQL; OCR dành cho luồng PDF được gọi riêng."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import time
import hashlib
import os

from backend.settings import load_settings
from backend.ocr import detection
from backend.cache import detection_cache
from backend.process import module_command
from backend.runtime import query_runtime


def process_ssc(work, settings, *, cleanup=False):
    """Lưu bảng SSC; PDF chỉ là chứng từ để người dùng đối chiếu thủ công.

    Không mở kho OCR, tìm bản PDF cũ hoặc nạp model khi bảng SSC
    còn thiếu đầu vào. Cấu hình OCR chỉ thuộc process_pdf.
    """
    from backend.storage.database import Database
    from backend.storage.service import store_report
    work = settings.processing_directory(work)
    source = json.loads((work/'source.json').read_text(encoding='utf-8'))
    if source.get('source_format') not in {'ssc_html_tables', 'rdp_json_tables'}:
        raise ValueError('Luồng SSC chỉ nhận bảng SSC; PDF cần nhập và xử lý riêng')
    with Database.from_env_file(settings.database_env) as database:
        identifier, _ = store_report(work, settings, database.sessions, cleanup=cleanup)
    return {'database_run_id': identifier, 'primary_source': 'rdp_table' if source.get('source_format') == 'rdp_json_tables' else 'ssc_table',
            'context_status': source.get('context_status'),
            'source_policy': 'ssc_only', 'supplement_run_id': None,
            'attachment_role': 'manual_cross_check'}


def process_pdf(work, settings, profile, *, resume=True, cleanup=False, batch_pages=10):
    """Chạy OCR theo lô, kiểm cache đầy đủ và lưu bảng PDF bằng cùng CLI hiện hành."""
    work = settings.processing_directory(work)
    source = json.loads((work/'source.json').read_text(encoding='utf-8'))
    environment = {k:v for k,v in os.environ.items() if k != 'PYTHONPATH'}
    def stage(name, python, arguments):
        print(f'Running PDF {name}', flush=True)
        result = subprocess.run(module_command(python, 'backend.cli', *arguments, '--config', Path(profile).resolve()),
                                cwd=settings.workspace, env=environment, capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=7200)
        (work/f'{name}.log').write_text(result.stdout+result.stderr, encoding='utf-8')
        if result.returncode:
            raise RuntimeError(f'PDF {name} thất bại; xem log trong thư mục xử lý. Nguồn và dữ liệu cũ được giữ nguyên.')
        return result.stdout
    reusable = False
    if resume:
        runtime = query_runtime(settings.detector_python, ['paddleocr','paddlepaddle','paddlex','pymupdf','numpy','pillow'])
        model = json.loads(settings.detector_lock.read_text(encoding='utf-8'))
        reusable = detection_cache(work, settings.workspace,
            hashlib.sha256(Path(detection.__file__).read_bytes()).hexdigest(), model['files_sha256'], runtime).reusable
    if not reusable:
        for first in range(1, source['pdf_pages']+1, batch_pages):
            last = min(source['pdf_pages'], first+batch_pages-1)
            stage(f'detect-{first}-{last}', settings.detector_python,
                  ['detect', '--work-dir', work, '--pages', f'{first}-{last}', *(['--append'] if first>1 else [])])
    stage('recognize', settings.inference_python, ['recognize', '--work-dir', work, '--pages', 'all'])
    output = stage('store', settings.inference_python, ['store', '--work-dir', work])
    result = json.loads(output.strip().splitlines()[-1])
    if cleanup:
        import shutil
        shutil.rmtree(settings.processing_directory(work))
    return result


# Điều phối nguồn SSC hoặc PDF đến database, chia detection thành lô và ghi trạng thái từng bước.
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', '--profile', dest='profile', type=Path, required=True)
    parser.add_argument('--detection-batch-pages', type=int, default=10, help='Process isolation bounds Paddle memory; every PDF page is still processed')
    parser.add_argument('--resume', action='store_true', help='Thu lại SSC hoặc nhập lại PDF; dùng cache OCR chỉ khi đủ độ phủ và cùng đầu vào')
    parser.add_argument('--keep-temporary', action='store_true')
    parser.add_argument('--collect-only', action='store_true')
    parser.add_argument('--ticker', action='append', required=True, help='Registered company; repeat for multiple companies')
    parser.add_argument('--year', type=int, required=True)
    parser.add_argument('--registry', type=Path)
    parser.add_argument('--source', choices=['ssc', 'pdf', 'ssc-pdf', 'ssc-first'], default=None,
                        help='ssc-pdf tự chọn PDF từ SSC; ssc đọc bảng HTML; pdf nhập file thủ công')
    parser.add_argument('--pdf', type=Path, help='PDF BCTC cần xử lý; chỉ dùng với một doanh nghiệp mỗi lần')
    parser.add_argument('--legal-name', help='Tên pháp lý cần đối chiếu nếu mã chưa được đăng ký')
    args = parser.parse_args()
    # Mặc định luôn là bảng SSC, kể cả khi còn cấu hình hybrid/pdf cũ.
    # Chỉ luồng được gọi rõ bằng --pdf/--source mới được chạy OCR.
    args.source = args.source or ('pdf' if args.pdf else 'ssc')
    if args.source == 'pdf' and (args.pdf is None or len(args.ticker) != 1):
        parser.error('Luồng PDF cần --pdf và đúng một --ticker')
    if args.source != 'pdf' and (args.pdf is not None or args.legal_name is not None):
        parser.error('--pdf/--legal-name chỉ thuộc luồng PDF thủ công')
    if args.pdf:
        args.pdf = args.pdf.resolve()
    args.profile = args.profile.resolve()
    if args.registry:
        args.registry = args.registry.resolve()
    if args.detection_batch_pages < 1:
        parser.error('--detection-batch-pages must be positive')
    settings = load_settings(args.profile)
    args.registry = args.registry or settings.source_registry
    WS = settings.workspace
    # Tiến trình con nhận đúng package đang chạy và dependencies của interpreter riêng; không truyền toàn bộ site-packages của tiến trình gọi sang môi trường khác.
    environment = {key: value for key, value in os.environ.items() if key != 'PYTHONPATH'}
    tickers = list(dict.fromkeys(args.ticker))
    inference = settings.inference_python
    log_dir = WS/'data/runs'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    log_dir.mkdir(parents=True)
    run = {'started_at': datetime.now(timezone.utc).isoformat(), 'target_year': args.year, 'tickers': tickers,
           'source': args.source,
           'mode': 'collection_only' if args.collect_only else 'catalog_through_database',
           'stages': [], 'completed': False}

    # Chạy bước bằng interpreter được chọn, ghi log và dừng pipeline nếu tiến trình con báo lỗi.
    def stage(name, python, arguments=(), reused=False):
        print(('Reusing ' if reused else 'Running ')+name, flush=True)
        start = time.monotonic()
        if reused:
            result = None
        else:
            result = subprocess.run(module_command(python, 'backend.cli', *arguments, '--config', args.profile),
                                    cwd=WS, env=environment, capture_output=True, text=True, encoding='utf-8', errors='replace')
            (log_dir/(name+'.log')).write_text(result.stdout+result.stderr, encoding='utf-8')
        run['stages'].append({'name': name, 'reused': reused, 'exit_code': None if reused else result.returncode,
                              'seconds': round(time.monotonic()-start, 3)})
        (log_dir/'run.json').write_text(json.dumps(run, indent=2), encoding='utf-8')
        if result and result.returncode:
            raise RuntimeError(f'{name} failed: {log_dir/(name+".log")}')
        return result

    try:
        # Tiếp nhận đủ nguồn trước khi mở database hoặc nạp model OCR.
        collected = []
        for ticker in tickers:
            input_stage = 'import-pdf' if args.source == 'pdf' else 'collect'
            arguments = [input_stage, '--ticker', ticker, '--year', args.year, '--registry', args.registry]
            if args.source != 'pdf':
                arguments += ['--financial-input', 'pdf' if args.source == 'ssc-pdf' else 'hybrid' if args.source == 'ssc-first' else 'ssc']
            if args.pdf:
                arguments += ['--pdf', args.pdf]
            if args.legal_name:
                arguments += ['--legal-name', args.legal_name]
            result = stage(ticker+('_import_pdf' if args.pdf else '_collect_ssc'), inference, arguments)
            work = Path(result.stdout.strip().splitlines()[-1])
            if args.source == 'ssc-pdf':
                result = stage(ticker+'_prepare_pdf', inference, ['prepare-pdf', '--work-dir', work])
                work = Path(result.stdout.strip().splitlines()[-1])
            collected.append((ticker, work))
        if not args.collect_only:
            stage('migrate', inference, ['migrate'])
            for ticker, work in collected:
                if args.source == 'ssc-first':
                    result = process_ssc(work, settings, cleanup=not args.keep_temporary)
                    run['stages'].append({'name': ticker+'_ssc_first_database', 'result': result})
                    continue
                if args.source == 'ssc':
                    # Bảng HTML là đầu vào trích số; không nạp model hoặc chạy OCR cho nhánh này.
                    stage(ticker+'_extract_store_readback', inference,
                          ['store', '--work-dir', work, *([] if args.keep_temporary else ['--cleanup'])])
                    continue
                result = process_pdf(work, settings, args.profile, resume=args.resume,
                                     cleanup=not args.keep_temporary, batch_pages=args.detection_batch_pages)
                run['stages'].append({'name': ticker+'_pdf_database', 'result': result})
        run['completed'] = True
    finally:
        run['finished_at'] = datetime.now(timezone.utc).isoformat()
        (log_dir/'run.json').write_text(json.dumps(run, indent=2), encoding='utf-8')
    print(f'Completed {run["mode"]}: {log_dir}', flush=True)


if __name__ == '__main__':
    main()
