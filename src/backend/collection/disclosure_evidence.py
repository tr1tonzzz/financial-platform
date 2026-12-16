"""Đọc chứng từ SSC đã thu, giữ trang/hash; kết quả luôn chờ người duyệt.

PDF có lớp chữ được đọc trực tiếp. Các trang scan còn thiếu được ghi rõ,
không coi không trích được điều khoản là không có cổ tức.
"""
from copy import deepcopy
import hashlib
from importlib.metadata import version
from pathlib import Path
import re

from backend.extraction.dividend_policy import cash_plan_facts, annual_policy_facts, fingerprint, policy_document_candidate


def inspect_disclosures(payload, workspace, ocr_pages=None):
    import pymupdf
    roots = [(Path(workspace)/p).resolve() for p in ('data/raw/ssc/disclosures', 'data/raw/rdp/disclosures')]
    references = {(r['url'], r['sha256']) for r in payload.get('provenance', [])}
    result = {'annual_cash_policies': [], 'cash_plans': [], 'documents': [], 'errors': [],
              'ocr_observations': [{'attachment_sha256': sha, 'page': page, 'provenance': data['provenance']}
                                   for (sha, page), data in (ocr_pages or {}).items()],
              'reader_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'parser_sha256': hashlib.sha256(Path(annual_policy_facts.__code__.co_filename).read_bytes()).hexdigest(),
              'pymupdf_version': version('pymupdf')}
    for document in (payload.get('supplementary_disclosures') or {}).get('documents', []):
        if document.get('ticker') != payload['ticker']:
            raise ValueError('Chứng từ không thuộc doanh nghiệp của bộ nguồn')
        if not policy_document_candidate(document):
            continue
        for attachment in document.get('attachments', []):
            # Tệp điều lệ/quy chế có thể đính kèm cùng tin nghị quyết; không
            # đưa chúng vào hàng đợi đọc điều khoản cổ tức chỉ vì chung tin.
            if re.search(r'điều lệ|dieu le|charter|quy chế|quy che|regulations', attachment.get('filename', ''), re.I):
                continue
            path = (Path(workspace)/attachment['path']).resolve()
            if (not any(path.is_relative_to(root) for root in roots) or (attachment['url'], attachment['sha256']) not in references
                    or hashlib.sha256(path.read_bytes()).hexdigest() != attachment['sha256']):
                raise ValueError('PDF chính sách thiếu hoặc hash không khớp')
            identity = {'document_id': document['document_id'], 'attachment_sha256': attachment['sha256']}
            if document.get('publication_date_status') == 'unknown':
                identity['publication_date_status'] = 'unknown'
            record = {**identity, 'pages_read': [], 'pages_needing_ocr': []}
            try:
                with pymupdf.open(path) as pdf:
                    if pdf.needs_pass or pdf.is_repaired or not 0 < len(pdf) <= 1000:
                        raise ValueError('PDF chính sách mã hóa, hỏng hoặc vượt giới hạn trang')
                    record['page_count'] = len(pdf)
                    for index, page in enumerate(pdf):
                        text = page.get_text(sort=True)
                        method, provenance = 'pdf_text', {}
                        supplied = (ocr_pages or {}).get((attachment['sha256'], index+1))
                        if supplied:
                            text, provenance = supplied['text'], supplied['provenance']
                            method = 'paddle_detection_vietocr'
                        if len(re.sub(r'\s+', '', text)) < 200:
                            record['pages_needing_ocr'].append(index+1)
                        else:
                            record['pages_read'].append(index+1)
                        for fact in [*annual_policy_facts(text), *cash_plan_facts(text)]:
                            if not payload['start_year'] <= fact['profit_year'] <= payload['end_year']:
                                continue
                            evidence = {**identity, **fact, 'page': index+1, 'method': method,
                                        'page_text_sha256': hashlib.sha256(text.encode()).hexdigest(),
                                        'provenance': deepcopy(provenance)}
                            key = 'cash_plans' if fact['decision'] == 'cash_dividend_plan' else 'annual_cash_policies'
                            result[key].append({**evidence, 'evidence_id': fingerprint(evidence)})
                    record['status'] = 'partial' if record['pages_needing_ocr'] else 'read'
            except (RuntimeError, ValueError) as error:
                record['status'] = 'unreadable'
                result['errors'].append({**identity, 'reason': str(error)})
            result['documents'].append(record)
    # Nhiều chứng từ có thể đồng ý hoặc mâu thuẫn. Giữ tất cả ứng viên để
    # người duyệt đối chiếu, không chọn số mới nhất hay số khớp tổng đã thu.
    payload['disclosure_evidence'] = result
    return payload


def retained_ocr_pages(payload, settings, replaced=()):
    """Đọc tiếp trang OCR đã kiểm chứng, không mất bằng chứng của PDF khác.

    Chỉ dùng lại khi nguồn, code, model, cấu hình, môi trường và ảnh/crop
    đều khớp. Không kế thừa quyết định duyệt sang bộ nguồn mới.
    """
    import json
    from backend.ocr import detection, recognition
    from backend.runtime import query_runtime
    evidence = payload.get('disclosure_evidence') or {}
    observations = evidence.get('ocr_observations', []) or [
        {'attachment_sha256': f['attachment_sha256'], 'page': f['page'], 'provenance': f['provenance']}
        for f in evidence.get('annual_cash_policies', []) if f['method'] == 'paddle_detection_vietocr']
    observations = [o for o in observations if (o['attachment_sha256'], o['page']) not in replaced]
    if not observations:
        return {}
    root = (settings.workspace/'runtime/processing').resolve()
    for observation in observations:
        proof = observation['provenance']
        path = (settings.workspace/proof['ocr_page_path']).resolve()
        if not path.is_relative_to(root) or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != proof['ocr_page_sha256']:
            raise ValueError('Trang OCR chính sách trước thiếu hoặc đã đổi hash; cần đọc lại')
    detector_runtime = query_runtime(settings.detector_python, ['paddleocr','paddlepaddle','paddlex','pymupdf','numpy','pillow'])
    recognizer_runtime = query_runtime(settings.inference_python, ['vietocr','torch','torchvision','numpy','pillow','einops','pyyaml'])
    model_files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in settings.paddle_model_dir.iterdir() if p.is_file()}
    weights_sha = hashlib.sha256(settings.vietocr_weights.read_bytes()).hexdigest()
    config_sha = hashlib.sha256(settings.vietocr_config.read_bytes()).hexdigest()
    output = {}
    for observation in observations:
        proof = observation['provenance']
        path = (settings.workspace/proof['ocr_page_path']).resolve()
        page = json.loads(path.read_text())
        detector, recognizer = proof['detector'], proof['recognizer']
        if (page['document_sha256'] != observation['attachment_sha256'] or page['pdf_page_index'] != observation['page']-1
                or page['recognizer_code_sha256'] != hashlib.sha256(Path(recognition.__file__).read_bytes()).hexdigest()
                or page['recognizer_model_sha256'] != weights_sha or page['config_sha256'] != config_sha
                or page['runtime_packages'] != recognizer_runtime
                or detector['detector_code_sha256'] != hashlib.sha256(Path(detection.__file__).read_bytes()).hexdigest()
                or detector['model_files_sha256'] != model_files or detector['packages'] != detector_runtime
                or any(t.get('error') or not t.get('finished_at') for t in [detector, recognizer])):
            raise ValueError('OCR chính sách trước khác nguồn/code/model/cấu hình/môi trường; cần đọc lại')
        for relative, sha in [(page['image'], page['image_sha256']), (page['detection_result'], page['detection_sha256']),
                              *[(e['crop_path'], e['crop_sha256']) for e in page['entries']]]:
            artifact = (settings.workspace/relative).resolve()
            if not artifact.is_relative_to(path.parent.parent) or hashlib.sha256(artifact.read_bytes()).hexdigest() != sha:
                raise ValueError('Ảnh/crop OCR chính sách trước thiếu hoặc đã đổi hash')
        output[(observation['attachment_sha256'], observation['page'])] = {
            'text': '\n'.join(e['text'] for e in page['entries']), 'provenance': proof}
    return output


def recognize_disclosure(payload, settings, profile, document_id, attachment_sha256, pages='all', dpi=180):
    """Đọc scan bằng đúng pipeline Paddle/crop/VietOCR hiện hành của project.

    Chọn trang là phạm vi xử lý rõ ràng; đọc một trang không trở thành xác
    nhận đã đọc hết nghị quyết. Mỗi lần gọi chạy detector/recognizer và kiểm
    lại ảnh, crop, model và danh tính trang trước khi nhận kết quả.
    """
    matches = [a for d in (payload.get('supplementary_disclosures') or {}).get('documents', [])
               if d['document_id'] == document_id and d.get('ticker') == payload['ticker'] and policy_document_candidate(d)
               for a in d['attachments'] if a['sha256'] == attachment_sha256]
    if len(matches) != 1:
        raise ValueError('Chọn đúng một PDF chính sách đã thu của doanh nghiệp')
    attachment = matches[0]
    path = (settings.workspace/attachment['path']).resolve()
    roots = [(settings.workspace/p).resolve() for p in ('data/raw/ssc/disclosures', 'data/raw/rdp/disclosures')]
    references = {(r['url'], r['sha256']) for r in payload.get('provenance', [])}
    if (not any(path.is_relative_to(root) for root in roots) or (attachment['url'], attachment_sha256) not in references
            or hashlib.sha256(path.read_bytes()).hexdigest() != attachment_sha256):
        raise ValueError('PDF chính sách thiếu hoặc hash không khớp')
    return recognize_pdf_pages(settings, profile, attachment, payload['ticker'], document_id, pages, dpi)


def recognize_pdf_pages(settings, profile, attachment, ticker, document_id, pages, dpi=180):
    """OCR selected pages of an immutable PDF, with the same evidence checks for both adapters."""
    import json
    import os
    import subprocess
    import pymupdf
    from uuid import uuid4
    from backend.artifacts import write_json
    from backend.process import module_command

    attachment_sha256 = attachment['sha256']
    path = (settings.workspace/attachment['path']).resolve()
    if not path.is_relative_to((settings.workspace/'data/raw').resolve()) or hashlib.sha256(path.read_bytes()).hexdigest() != attachment_sha256:
        raise ValueError('PDF nguồn đã đổi trước khi OCR')
    with pymupdf.open(path) as pdf:
        page_count = len(pdf)
    indices = set(range(page_count)) if pages == 'all' else set()
    if pages != 'all':
        for token in pages.split(','):
            if not re.fullmatch(r'\d+(?:-\d+)?', token):
                raise ValueError('Phạm vi trang OCR không hợp lệ')
            bounds = [int(n) for n in token.split('-')]
            if not 1 <= bounds[0] <= bounds[-1] <= page_count:
                raise ValueError('Trang OCR nằm ngoài chứng từ')
            indices.update(range(bounds[0]-1, bounds[-1]))
    if not indices:
        raise ValueError('Chưa chọn trang OCR')
    selected = ','.join(str(n+1) for n in sorted(indices))
    # Giữ ảnh/crop của mỗi lượt độc lập: chạy lại DPI hoặc code mới không
    # ghi đè bằng chứng mà một quyết định duyệt cũ đang tham chiếu.
    work = settings.workspace/'runtime/processing'/f'dividend-policy-{attachment_sha256[:16]}'/uuid4().hex
    work.mkdir(parents=True, exist_ok=True)
    write_json(work/'source.json', {**attachment, 'pdf_pages': page_count, 'ticker': ticker,
                                  'document_id': document_id, 'source_format': 'pdf'})
    environment = {**os.environ, 'OMP_NUM_THREADS': '1', 'PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK': 'True'}
    for stage, python in [('detect', settings.detector_python), ('recognize', settings.inference_python)]:
        arguments = ['--config', Path(profile).resolve(), '--work-dir', work, '--pages', selected]
        if stage == 'detect':
            arguments += ['--dpi', str(dpi)]
        completed = subprocess.run(module_command(python, 'backend.cli', stage, *arguments), cwd=settings.workspace,
                                   env=environment, capture_output=True, text=True, timeout=7200)
        (work/f'{stage}.log').write_text(completed.stdout+completed.stderr, encoding='utf-8')
        if completed.returncode:
            raise ValueError(f'OCR chính sách lỗi ở bước {stage}; xem {work/stage}.log')
    traces = {stage: json.loads((work/stage/'run.json').read_text()) for stage in ['detection', 'ocr']}
    for stage, trace in traces.items():
        if (trace.get('error') or not trace.get('finished_at')
                or trace.get('pdf_sha256', trace.get('document_sha256')) != attachment_sha256
                or {p['pdf_page_index'] for p in trace['pages']} != indices):
            raise ValueError('OCR chính sách chưa hoàn tất đúng phạm vi trang và chứng từ')
    result = {}
    for index in sorted(indices):
        page_path = work/'ocr'/f'page-{index+1:03}.json'
        page = json.loads(page_path.read_text())
        if page['document_sha256'] != attachment_sha256 or page['pdf_page_index'] != index:
            raise ValueError('OCR chính sách không khớp danh tính trang')
        # Không nhận đường dẫn ảnh/crop ở ngoài work hoặc file đã đổi hash.
        for relative, sha in [(page['image'], page['image_sha256']), (page['detection_result'], page['detection_sha256']),
                              *[(e['crop_path'], e['crop_sha256']) for e in page['entries']]]:
            target = (settings.workspace/relative).resolve()
            if not target.is_relative_to(work.resolve()) or hashlib.sha256(target.read_bytes()).hexdigest() != sha:
                raise ValueError('Ảnh/crop OCR chính sách thiếu hoặc hash không khớp')
        text = '\n'.join(e['text'] for e in page['entries'])
        result[(attachment_sha256, index+1)] = {'text': text, 'provenance': {
            'ocr_page_path': str(page_path.relative_to(settings.workspace)),
            'ocr_page_sha256': hashlib.sha256(page_path.read_bytes()).hexdigest(),
            'detector': traces['detection'], 'recognizer': traces['ocr']}}
    return result
