"""Đọc PDF do operator cung cấp và bổ sung chứng từ vào payload sổ cổ tức.

Module chỉ xử lý tệp và payload; đọc/ghi PostgreSQL nằm ở `backend.storage.dividends`.
"""
from datetime import datetime, timezone
import hashlib
import re

from backend.artifacts import save_source
from backend.collection.pdf import read_pdf
from backend.collection.disclosure_evidence import recognize_pdf_pages
from backend.collection.models import fold
from backend.extraction.dividends import iso_date, parse_notice_text
from backend.extraction.dividend_policy import annual_policy_facts, cash_plan_facts, fingerprint


def receive_pdf(path, workspace):
    data, _, sha = read_pdf(path)
    relative = f'data/raw/manual/dividends/{sha}.pdf'
    save_source(workspace/relative, data)
    return {'filename': path.name, 'sha256': sha, 'path': relative, 'provider': 'operator_pdf',
            'url': f'urn:sha256:{sha}'}


def read_pages(ref, ticker, settings, profile):
    import pymupdf
    path = settings.workspace/ref['path']
    data, _, sha = read_pdf(path)
    if sha != ref['sha256']:
        raise ValueError('PDF đã lưu không khớp hash.')
    with pymupdf.open(stream=data, filetype='pdf') as document:
        pages = [{'page': page.number + 1, 'text': page.get_text(sort=True), 'method': 'pdf_text'}
                 for page in document]
    # Scan có thể vẫn có chữ ký số hoặc số trang trong lớp chữ.
    scan = [str(p['page']) for p in pages if len(re.sub(r'\s+', '', p['text'])) < 100]
    if scan:
        ocr = recognize_pdf_pages(settings, profile, ref, ticker, sha, ','.join(scan))
        for p in pages:
            result = ocr.get((sha, p['page']))
            if result:
                p.update(text=result['text'], method='paddle_detection_vietocr', provenance=result['provenance'])
    return pages


def add_document(payload, ref, pages, kind, published, target_id=None):
    ticker = payload['ticker']
    text = '\n'.join(p['text'] for p in pages)
    identities = {s.upper() for s in re.findall(r'Mã\s+(?:chứng khoán|cổ phiếu|CK)(?:[ \t]*/[^:\n]{1,65})?\s*[:：]\s*([A-Z0-9]{2,12})\b', text, re.I)}
    if identities and identities != {ticker}:
        raise ValueError('Mã chứng khoán trong PDF khác mã đã chọn.')
    if not text.strip():
        raise ValueError('Chưa đọc được nội dung PDF để đối chiếu.')
    identifier = 'pdf-' + ref['sha256']
    target = next((n for n in payload['notices'] if n['notice_id'] == target_id), None)
    if target_id and (not target or kind != 'notice'):
        raise ValueError('Thông báo liên kết không thuộc bộ nguồn hoặc loại chứng từ đã chọn.')
    payload['provenance'].append(ref)
    item = {'kind': kind, 'source': ref, 'pages': pages, 'published_date_declared': published,
            'target_notice_id': target_id, 'ticker_read': ticker if identities else None}
    payload.setdefault('manual_documents', []).append(item)
    read_metadata(item, pages, kind, published)
    if kind == 'resolution':
        add_resolution(payload, ref, pages, text, item, published, identifier)
    else:
        add_notice(payload, ref, text, item, published, identifier, target)


def read_metadata(item, pages, kind, published):
    header = pages[0]['text'][:1800]
    if kind == 'resolution':
        # Một PDF có thể mở đầu bằng công văn công bố với số và ngày riêng.
        # Chỉ lấy metadata từ trang mang tiêu đề nghị quyết; giữ trang bìa làm nguồn.
        headings = [p for p in pages if re.search(r'(?im)^\s*NGHỊ QUYẾT(?:\s*$|[ \t]+(?:CỦA|HỘI ĐỒNG|ĐẠI HỘI|HĐQT|ĐHĐCĐ)\b)', p['text'])
                    and not re.search(r'(?im)^\s*CÔNG BỐ THÔNG TIN', p['text'])]
        header = headings[0]['text'][:1800] if len(headings) == 1 else ''
        item['metadata_page'] = headings[0]['page'] if len(headings) == 1 else None
    number = re.search(r'(?im)^\s*Số\s*:\s*([^\s,;]{1,65})', header)
    signed = re.search(r'ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(20\d{2})', header, re.I)
    item.update(document_number=number[1] if number else None,
                document_date=iso_date('/'.join(signed.groups())) if signed else None)
    if item['document_date'] and item['document_date'] != published:
        raise ValueError(f"Ngày đã nhập {published} khác ngày đọc được {item['document_date']}. Đối chiếu ngày ký trên văn bản.")


def add_resolution(payload, ref, pages, text, item, published, identifier):
    ticker = payload['ticker']
    if ('nghi quyet' not in fold(text) or 'co tuc' not in fold(text)
            or any(re.search(r'(?im)^\s*(?:\(\s*)?dự thảo\b', p['text']) for p in pages)):
        raise ValueError('Chưa xác định được nghị quyết chính thức trong PDF.')
    header = next((p['text'][:1800] for p in pages if p['page'] == item['metadata_page']), '')
    issuer = re.search(r'(?im)^\s*(?:NGHỊ QUYẾT\s+(?:CỦA\s+)?)?(ĐẠI HỘI ĐỒNG CỔ ĐÔNG|HỘI ĐỒNG QUẢN TRỊ|ĐHĐCĐ|HĐQT)\b', header)
    item['issuing_body'] = issuer[1] if issuer else None
    documents = payload.setdefault('supplementary_disclosures', {'documents': [], 'errors': []})
    if documents.get('status') in {None, 'not_requested', 'not_needed', 'not_configured'}:
        documents['status'] = 'uploaded'
    doc = {'ticker': ticker, 'document_id': identifier, 'source': ref, 'attachments': [ref],
           'published_date': published, 'report_type': 'Nghị quyết', 'title': ref['filename'],
           'policy_status': 'pending_review'}
    documents['documents'].append(doc)
    evidence = payload.setdefault('disclosure_evidence', {})
    # Khoản theo đợt trong nghị quyết là điều khoản để đối chiếu; chỉ thông báo mới tạo sự kiện.
    item['clauses'] = []
    for page in pages:
        sentences = re.split(r'(?<=[.;])\s+(?=[A-ZÀ-ỸĐ])|\n\s*\n', page['text'])
        for sentence in sentences:
            excerpt = ' '.join(sentence.split())
            for match in re.finditer(r'(?:tạm ứng|còn lại|đợt\s+\d+)[^.;]{0,130}?(?:cổ tức|năm)|cổ tức[^.;]{0,100}?(?:đợt\s+\d+|còn lại)', excerpt, re.I):
                begin = max(0, match.start() - 40)
                clause = excerpt[begin:match.end()+130]
                item['clauses'].append({'scope': 'installment', 'page': page['page'], 'excerpt': clause})
                break
    for p in pages:
        for key, parser in [('annual_cash_policies', annual_policy_facts), ('cash_plans', cash_plan_facts)]:
            for fact in parser(p['text']):
                fact.update(document_id=identifier, attachment_sha256=ref['sha256'], page=p['page'],
                            method=p['method'], page_text_sha256=hashlib.sha256(p['text'].encode()).hexdigest(),
                            provenance=p.get('provenance', {}))
                item['clauses'].append({'scope': 'plan' if key == 'cash_plans' else 'annual',
                                        'page': p['page'], 'excerpt': fact.get('excerpt', ''),
                                        'year': fact['profit_year'],
                                        'amount': fact.get('total_dps_vnd', fact.get('planned_dps'))})
                evidence.setdefault(key, []).append({**fact, 'evidence_id': fingerprint(fact)})


def add_notice(payload, ref, text, item, published, identifier, target):
    ticker = payload['ticker']
    if re.search(r'(?im)^\s*NGHỊ QUYẾT\s*$', text):
        raise ValueError('Đây là nghị quyết. Chọn loại PDF nghị quyết cổ tức.')
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    subject = next((s for s in lines if re.search(r'(?:điều chỉnh|đính chính|thay đổi|hủy|huỷ).{0,100}(?:thông báo|cổ tức|thanh toán)', s, re.I)), None)
    title = subject or next((s for s in lines if 'cổ tức' in s.lower()), lines[0])
    notice = parse_notice_text(text, ticker, title, published, {'Mã chứng khoán': ticker} if item['ticker_read'] else {})
    item['notice_fields'] = {k: notice[k] for k in ('kind', 'record_date', 'scheduled_payment_date', 'total_dps_vnd')}
    if target and notice['kind'] != 'amendment':
        # Chứng từ bổ sung cho đợt đã có không tạo thêm khoản DPS.
        if target['kind'] not in {'cash_dividend', 'mixed', 'amendment'}:
            raise ValueError('Chọn thông báo cổ tức tiền mặt cần đối chiếu.')
        target.setdefault('supporting_pdfs', []).append(ref)
    else:
        notice.update(notice_id=identifier, source=ref)
        if target:
            if not target.get('published_date') or target['published_date'] > published:
                raise ValueError('Kiểm tra ngày văn bản và thông báo gốc.')
            notice['operator_target_id'] = target['notice_id']
        # Ngày do PDF thủ công nêu chưa được xác minh theo hợp đồng nguồn VSDC.
        notice['pdf_ex_date'] = notice.pop('ex_date')
        notice['ex_date'] = None
        notice.pop('vsdc_ex_date_status', None)
        payload['notices'].append(notice)


def manual_duplicate(payload, ref, year, kind, published, target_id):
    """True khi PDF đã nhập đúng với cùng thông tin; khác thông tin hoặc trùng chứng từ tự động thì báo lỗi.

    Kiểm trước khi đọc trang để PDF trùng không phải OCR lại.
    """
    for item in payload.get('manual_documents', []):
        if item['source']['sha256'] == ref['sha256']:
            if (kind, published, target_id, year) != (item['kind'], item['published_date_declared'],
                    item['target_notice_id'], item['requested_year']):
                raise ValueError('PDF đã nhập với thông tin khác. Mở phiên bản đã lưu để đối chiếu.')
            return True
    if any(r['sha256'] == ref['sha256'] for r in payload['provenance']):
        raise ValueError('PDF đã có trong chứng từ của bộ nguồn. Mở bản đã lưu để đối chiếu.')
    return False


def empty_collection(ticker, year):
    """Bộ nguồn đầu tiên của doanh nghiệp khi chưa có lần thu VSDC nào."""
    return {'ticker': ticker, 'notices': [], 'provenance': [], 'start_year': year, 'end_year': year,
            'expected_pages': 0, 'pages_visited': 0, 'catalog_count': 0, 'security_url': None}


def attach_pdf(payload, parent_id, ref, pages, year, kind, published, target_id):
    """Thêm PDF vào bản sao payload thành phiên bản mới chờ duyệt.

    Lần thêm PDF đầu tiên tách chính sách nguồn tự động ra khỏi chính sách của
    phiên bản mới, để kiểm nguồn VSDC cũ vẫn theo hợp đồng ban đầu.
    """
    now = datetime.now(timezone.utc)
    if not payload.get('manual_documents'):
        payload['catalog_observation'] = {k: payload[k] for k in ('as_of', 'start_year', 'end_year',
            'retrieved_at', 'catalog_complete') if k in payload}
        automatic = payload.pop('data_source_policy', None)
        payload['automatic_source_policy'] = automatic
        payload['data_source_policy'] = {
            'schema_version': 1, 'mode': 'operator_pdf',
            'assignments': [*(automatic or {}).get('assignments', []),
                            {'provider': 'operator_pdf', 'label': 'PDF do operator cung cấp',
                             'fields': ['notice', 'resolution', 'page_evidence']}],
            'rules': ['Các PDF nhập tay bổ sung chứng từ để đối chiếu. Chưa xác nhận độ phủ cả năm.']}
    payload.update(start_year=min(year, payload['start_year']), end_year=max(year, payload['end_year']),
                   catalog_complete=False, acquisition_mode='operator_pdf', parent_collection_id=parent_id,
                   as_of=now.date().isoformat(), retrieved_at=now.isoformat())
    add_document(payload, ref, pages, kind, published, target_id)
    payload['manual_documents'][-1]['requested_year'] = year
    return payload


def link_pdf(payload, collection_id, sha, target_id):
    """Gắn PDF đã nhập vào một thông báo tiền mặt; trả payload phiên bản mới, giữ lịch sử."""
    identifier = 'pdf-' + sha
    item = next((d for d in payload.get('manual_documents', []) if d['source']['sha256'] == sha), None)
    notices = {n['notice_id']: n for n in payload['notices']}
    target, original = notices.get(target_id), notices.get(identifier)
    if (not item or item['kind'] != 'notice' or item['target_notice_id'] or not original or not target
            or target_id == identifier or target['kind'] not in {'cash_dividend', 'mixed'}):
        raise ValueError('Chọn một thông báo tiền mặt khác trong cùng bộ nguồn.')
    if original['kind'] == 'amendment':
        if not target.get('published_date') or target['published_date'] > item['published_date_declared']:
            raise ValueError('Thông báo gốc phải có trước bản điều chỉnh.')
        original['operator_target_id'] = target_id
    else:
        if original.get('supporting_pdfs') or any(d.get('target_notice_id') == identifier for d in payload['manual_documents']):
            raise ValueError('Thông báo này đã có chứng từ liên kết; cần giữ quan hệ nguồn hiện có.')
        target.setdefault('supporting_pdfs', []).append(item['source'])
        payload['notices'].remove(original)
    item['target_notice_id'] = target_id
    payload['parent_collection_id'] = collection_id
    return payload
