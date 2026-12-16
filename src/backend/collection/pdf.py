"""Tiếp nhận file PDF; khai báo của người dùng chỉ là đích cần đối chiếu với nội dung."""
from datetime import datetime, timezone
import hashlib
from pathlib import Path

from .models import CollectionError, fold
from backend.artifacts import save_source, write_json


MAX_MANUAL_PDF_BYTES = 50 * 1024 * 1024


def prepare_ssc_pdf(work_dir, settings):
    """Tiếp nhận PDF do discovery SSC chọn, không cần nhập đường dẫn từng báo cáo.

    Giữ liên kết với bộ bảng/danh mục ban đầu; tạo work riêng để không thay
    provenance của lượt OCR thủ công đã tồn tại cho cùng một PDF.
    """
    import json
    import pymupdf
    work = settings.processing_directory(work_dir)
    parent = json.loads((work/'source.json').read_text(encoding='utf-8'))
    coverage = parent.get('discovery') or {}
    if (parent.get('acquisition_mode') != 'automatic_ssc_catalog'
            or not coverage.get('complete') or coverage.get('pages_visited') != coverage.get('expected_pages')
            or len(coverage.get('records', [])) != coverage.get('record_count')):
        raise CollectionError('incomplete_catalog', 'Chưa có discovery SSC đủ độ phủ để chọn PDF')
    def verified(relative, digest):
        path = (settings.workspace/relative).resolve()
        if (not path.is_relative_to((settings.workspace/'data/raw').resolve()) or not path.is_file()
                or hashlib.sha256(path.read_bytes()).hexdigest() != digest):
            raise CollectionError('pdf_source_mismatch', 'Nguồn SSC/PDF mất hoặc không khớp hash')
        return path
    payload = json.loads(verified(parent['path'], parent['sha256']).read_text(encoding='utf-8'))
    if (payload['ticker'], payload['fiscal_year'], payload['scope']) != (parent['ticker'], parent['fiscal_year'], parent['scope']):
        raise CollectionError('ssc_context_mismatch', 'PDF không khớp ngữ cảnh bộ nguồn SSC')
    attachment = parent.get('attachment')
    if not attachment:
        raise CollectionError('missing_pdf_attachment', 'Tin SSC không có PDF BCTC được chọn duy nhất')
    pdf = verified(attachment['path'], attachment['sha256'])
    if not pdf.read_bytes().startswith(b'%PDF-'):
        raise CollectionError('invalid_pdf', 'Đính kèm không có định dạng PDF')
    with pymupdf.open(pdf) as document:
        if document.needs_pass or document.is_repaired or not 0 < len(document) <= 1000:
            raise CollectionError('unreadable_pdf', 'PDF mã hóa, hỏng hoặc vượt giới hạn trang')
        pages = len(document)
    name = payload['context'].get('legal_name', '').strip()
    if not name or not payload['context'].get('verified'):
        raise CollectionError('ssc_context_mismatch', 'Chưa xác minh đơn vị lập báo cáo SSC')
    source = {**{k: parent[k] for k in ['ticker', 'fiscal_year', 'scope', 'catalog_url', 'published_at',
                                      'retrieved_at', 'collector_code_sha256', 'source_config_sha256'] if k in parent},
              'path': attachment['path'], 'sha256': attachment['sha256'], 'url': parent.get('url'),
              'pdf_pages': pages, 'source_format': 'pdf', 'acquisition_mode': 'automatic_ssc_pdf',
              'original_filename': attachment.get('catalog_filename') or attachment.get('filename'),
              'expected_legal_name': name, 'expected_period': 'annual', 'expected_scope': parent['scope'],
              'expected_assurance': 'audited', 'expected_language': 'vi',
              'context_status': 'pending_content_verification',
              'ssc_source': {'path': parent['path'], 'sha256': parent['sha256'],
                             'selected_record_id': parent.get('selected_record_id'),
                             'observation_path': parent.get('observation_path')},
              'selection_method': parent.get('selection_method')}
    destination = settings.workspace/'runtime/processing'/f'{source["ticker"]}-{source["fiscal_year"]}-ssc-pdf-{source["sha256"][:12]}'
    destination.mkdir(parents=True, exist_ok=True)
    write_json(destination/'source.json', source)
    return destination


def read_pdf(path, max_bytes=MAX_MANUAL_PDF_BYTES):
    """Validate uploaded bytes before retaining a source or queuing OCR."""
    if not path.is_file() or not 0 < path.stat().st_size <= max_bytes:
        raise CollectionError('invalid_pdf_size', 'File PDF không tồn tại, rỗng hoặc vượt giới hạn dung lượng')
    data = path.read_bytes()
    if len(data) > max_bytes or not data.startswith(b'%PDF-'):
        raise CollectionError('invalid_pdf', 'Nội dung file không phải PDF hợp lệ')
    import pymupdf
    try:
        with pymupdf.open(stream=data, filetype='pdf') as doc:
            if doc.needs_pass or not 0 < len(doc) <= 1000 or doc.is_repaired:
                raise CollectionError('unreadable_pdf', 'PDF mã hóa, bị lỗi cấu trúc hoặc vượt giới hạn trang')
            pages = len(doc)
    except RuntimeError as exc:
        raise CollectionError('unreadable_pdf', 'Không mở được cấu trúc PDF') from exc
    digest = hashlib.sha256(data).hexdigest()
    return data, pages, digest


# Kiểm file và tên pháp lý, lưu PDF bất biến theo hash rồi tạo work với ngữ cảnh chờ xác minh bằng OCR.
def ingest_pdf(path, target, registry, workspace, legal_name=None, max_bytes=MAX_MANUAL_PDF_BYTES):
    if target.scope != 'consolidated' or target.assurance != 'audited':
        raise CollectionError('unsupported_pdf_context', 'OCR PDF hiện hỗ trợ BCTC hợp nhất kiểm toán')
    path, workspace = Path(path).resolve(), Path(workspace).resolve()
    issuer = registry.get('sources', {}).get(target.ticker, {})
    if legal_name and issuer.get('legal_name') and fold(legal_name) != fold(issuer['legal_name']):
        raise CollectionError('issuer_name_conflict', 'Tên pháp lý cung cấp khác mã đã đăng ký')
    legal_name = legal_name or issuer.get('legal_name')
    if not legal_name or not legal_name.strip():
        raise CollectionError('missing_issuer_name', 'PDF thủ công cần tên pháp lý: đăng ký mã hoặc dùng --legal-name')
    data, pages, digest = read_pdf(path, max_bytes)
    raw = workspace/'data/raw/manual'/f'{digest}.pdf'
    save_source(raw, data)
    work = workspace/'runtime/processing'/f'{target.ticker}-{target.year}-pdf-{digest[:12]}'
    work.mkdir(parents=True, exist_ok=True)
    source = {'ticker': target.ticker, 'fiscal_year': target.year, 'scope': target.scope,
              'path': str(raw.relative_to(workspace)), 'sha256': digest, 'pdf_pages': pages,
              'source_format': 'pdf', 'acquisition_mode': 'manual_pdf',
              'original_filename': path.name, 'expected_legal_name': legal_name.strip(),
              'expected_period': target.period, 'expected_scope': target.scope,
              'expected_assurance': target.assurance, 'expected_language': target.language,
              'context_status': 'pending_content_verification',
              'retrieved_at': datetime.now(timezone.utc).isoformat()}
    write_json(work/'source.json', source)
    observation = workspace/'data/raw/manual/observations'/(
        datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
    write_json(observation, source)
    return work
