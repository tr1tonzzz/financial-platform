"""Dùng chung parser cho báo cáo đầu vào; lưu sáu chỉ tiêu đích và thông tin truy vết tối thiểu."""
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
from .repository import persist, read_statements
from backend.ocr import detection as detection_service, recognition as recognition_service

from backend.extraction import parser as financial_parser
from backend.extraction import normalization
from backend.extraction import pdf_statements
from backend.runtime import runtime_packages, query_runtime


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')




# Phân nhánh SSC/PDF, kiểm đầy đủ bằng chứng xử lý rồi lưu database và xuất kết quả đọc lại.
def store_report(work_dir, settings, sessions, cleanup=False):
    WS = settings.workspace
    work = settings.processing_directory(work_dir)
    source = json.loads((work/'source.json').read_text(encoding='utf-8'))
    if source.get('source_format') == 'rdp_json_tables':
        from .rdp import store_rdp
        return store_rdp(work, source, settings, sessions, cleanup=cleanup)
    if source.get('source_format') == 'ssc_html_tables':
        from .statements import store_statements
        return store_statements(work, source, settings, sessions, cleanup)
    if source.get('acquisition_mode') not in {'manual_pdf', 'automatic_ssc_pdf'} or source.get('source_format') != 'pdf':
        raise ValueError('Chỉ nhận bảng SSC hoặc PDF đã thu/nhập qua luồng nguồn được hỗ trợ')
    pdf = (WS/source['path']).resolve()
    if not pdf.is_relative_to((WS/'data/raw').resolve()) or hashlib.sha256(pdf.read_bytes()).hexdigest() != source['sha256']:
        raise ValueError('Original PDF identity mismatch')
    detection_run = json.loads((work/'detection/run.json').read_text(encoding='utf-8'))
    recognition_run = json.loads((work/'ocr/run.json').read_text(encoding='utf-8'))
    pages = [json.loads(p.read_text(encoding='utf-8')) for p in sorted((work/'ocr').glob('page-*.json'))]
    # Chạy thử thành công trên một trang/lô chưa chứng minh đã xử lý đầy đủ tài liệu.
    # Từ chối kết quả OCR thiếu trang trước khi bắt đầu transaction database.
    if not detection_run.get('finished_at') or not recognition_run.get('finished_at') or detection_run['error'] or recognition_run['error'] or len(pages) != detection_run['pdf_pages']:
        raise ValueError('All-page OCR incomplete; do not store a partial run')
    if detection_run['pdf_sha256'] != source['sha256'] or recognition_run['document_sha256'] != source['sha256']:
        raise ValueError('Run source mismatch')
    if {p['pdf_page_index'] for p in detection_run['pages']} != set(range(detection_run['pdf_pages'])) or {p['pdf_page_index'] for p in recognition_run['pages']} != set(range(detection_run['pdf_pages'])):
        raise ValueError('Stage page coverage mismatch')
    if {p['pdf_page_index'] for p in pages} != set(range(detection_run['pdf_pages'])):
        raise ValueError('Page coverage mismatch')
    if detection_run['pdf_pages'] != source['pdf_pages']:
        raise ValueError('Số trang OCR khác PDF đã tiếp nhận')
    config_hash = hashlib.sha256((settings.vietocr_config).read_bytes()).hexdigest()
    model_hash = json.loads((settings.vietocr_lock).read_text(encoding='utf-8'))['weights_sha256']
    if recognition_run.get('config_sha256') != config_hash or recognition_run.get('recognizer_model_sha256') != model_hash:
        raise ValueError('Metadata lượt nhận diện khác cấu hình/model đã khóa')
    if hashlib.sha256(settings.vietocr_weights.read_bytes()).hexdigest() != model_hash:
        raise ValueError('Model VietOCR hiện tại khác hash đã khóa')
    detector_models = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in settings.paddle_model_dir.iterdir() if p.is_file()}
    if (detector_models != json.loads(settings.detector_lock.read_text())['files_sha256']
            or detector_models != detection_run['model_files_sha256']):
        raise ValueError('Model Paddle hiện tại khác model tạo kết quả phát hiện')
    if (recognition_run['packages'] != runtime_packages(['vietocr','torch','torchvision','numpy','pillow','einops','pyyaml'])
            or detection_run['packages'] != query_runtime(settings.detector_python,
                ['paddleocr','paddlepaddle','paddlex','pymupdf','numpy','pillow'])):
        raise ValueError('Môi trường OCR đã đổi; cần chạy lại thay vì dùng cache cũ')
    recognizer_code = hashlib.sha256(Path(recognition_service.__file__).read_bytes()).hexdigest()
    if recognition_run.get('recognizer_code_sha256') != recognizer_code:
        raise ValueError('Recognizer code changed; rerun recognition rather than relabeling old OCR')
    detector_code = hashlib.sha256(Path(detection_service.__file__).read_bytes()).hexdigest()
    if detection_run.get('detector_code_sha256') != detector_code:
        raise ValueError('Detector code changed; regenerate detection before storing')
    for page in pages:
        if page['document_sha256'] != source['sha256'] or page['engine'] != 'PaddleDetection+VietOCR' or page['config_sha256'] != config_hash or page['recognizer_model_sha256'] != model_hash:
            raise ValueError('OCR source/engine/config/model mismatch')
        if page.get('recognizer_code_sha256') != recognizer_code or page.get('runtime_packages') != recognition_run['packages']:
            raise ValueError('OCR page code/runtime differs from its recognition run')
        detection = (WS/page['detection_result']).resolve()
        if not detection.is_relative_to(work) or hashlib.sha256(detection.read_bytes()).hexdigest() != page['detection_sha256']:
            raise ValueError('Detection evidence mismatch')
        detected = json.loads(detection.read_text(encoding='utf-8'))
        if {e['id']:e['crop_sha256'] for e in detected['entries']} != {e['id']:e['crop_sha256'] for e in page['entries']}:
            raise ValueError('Not every detected region was recognized')
        for entry in page['entries']:
            crop = (WS/entry['crop_path']).resolve()
            if not crop.is_relative_to(work) or hashlib.sha256(crop.read_bytes()).hexdigest() != entry['crop_sha256']:
                raise ValueError('Crop evidence mismatch')
    # PDF tự lấy từ SSC và PDF người vận hành tải lên đi cùng bộ đọc bảng,
    # để hai nguồn PDF cho cùng loại kết quả (bảng + sáu chỉ tiêu) khi đối chiếu.
    rows, statements, summary = pdf_statements.parse_pdf_statements(pages, source)
    summary['pdf_table_parser_sha256'] = hashlib.sha256(Path(pdf_statements.__file__).read_bytes()).hexdigest()
    if not summary['context']['verified']:
        # Khai báo đích khi nhập không chứng minh PDF đúng doanh nghiệp/kỳ/phạm vi.
        # Giữ file và OCR để kiểm lại, không gắn chứng từ sai vào báo cáo trong database.
        save(work/'context-check.json', summary['context'])
        raise ValueError('Nội dung PDF chưa khớp báo cáo chỉ định: '+str(summary['context']['checks']))
    summary.update({'pdf_pages': detection_run['pdf_pages'], 'all_pages_processed': True,
                    'parser_sha256': hashlib.sha256(Path(financial_parser.__file__).read_bytes()).hexdigest(),
                    'normalization_sha256': hashlib.sha256(Path(normalization.__file__).read_bytes()).hexdigest(),
                    'dpi': detection_run['dpi'], 'detector_packages': detection_run['packages'],
                    'recognizer_packages': recognition_run['packages'], 'detector_config': detection_run['config'],
                    'detector_model_hashes': detection_run['model_files_sha256'],
                    'recognizer_model_sha256': model_hash, 'recognition_config_sha256': config_hash,
                    'recognizer_code_sha256': recognizer_code, 'detector_code_sha256': detector_code,
                    'line_preprocessing_versions': sorted({e.get('preprocessing_version', 1) for p in pages for e in p['entries']}),
                    'recognition_cache_entries': sum(p.get('cached_entries', 0) for p in recognition_run['pages']),
                    'recognition_recomputed_entries': sum(p.get('recomputed_entries', len(p['entries']) if isinstance(p.get('entries'),list) else p['entries']) for p in recognition_run['pages']),
                    'checked_at': datetime.now(timezone.utc).isoformat(),
                    'scope': 'Vietnamese calendar-year consolidated financial statements; six core targets'})
    source['context_status'] = 'verified_pdf_statements'
    source['scope'] = 'consolidated'
    run_id, output = persist(source, rows, summary, sessions, statements=statements)
    if sorted(read_statements(run_id, sessions), key=lambda t:t['key']) != sorted(statements, key=lambda t:t['key']):
        raise ValueError('PDF statement readback mismatch')
    # Cùng một PDF có thể vào bằng hai đường (SSC tự động, tải lên); tách thư mục để lần sau không ghi đè bản xuất của lần trước.
    kind = 'manual-pdf' if source['acquisition_mode'] == 'manual_pdf' else 'pdf'
    destination = WS/'data/processed'/f'{source["ticker"]}-{source["fiscal_year"]}-{kind}-{source["sha256"][:12]}'
    destination.mkdir(parents=True, exist_ok=True)
    save(destination/'source.json', source)
    save(destination/'processing.json', summary)
    save(destination/'candidates.json', rows)
    save(destination/'statements.json', statements)
    with (destination/'database-readback.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(output[0]))
        writer.writeheader()
        writer.writerows(output)
    print(json.dumps({'ticker': source['ticker'], 'pdf_pages': len(pages), 'present': summary['present_count'],
                      'targets': 6, 'context': summary['context'], 'database_run_id': run_id,
                      'selected_statement_pages': sorted({i+1 for t in statements for i in t['metadata'].get('pdf_pages', [])}),
                      'primary_ready': summary.get('primary_ready'),
                      'output': str(destination)}, ensure_ascii=False), flush=True)
    if cleanup:
        # Chỉ xóa thư mục xử lý báo cáo đã cấu hình sau khi lưu dữ liệu và đọc lại đối chiếu chính xác thành công; vẫn giữ PDF gốc và kết quả đã xử lý.
        expected = WS/'runtime/processing'
        if not work.is_relative_to(expected.resolve()) or work == expected.resolve():
            raise ValueError('Cleanup outside task temporary directory')
        shutil.rmtree(work)

    return run_id, destination
