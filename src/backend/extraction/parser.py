"""Xác định bảng, cột và dòng theo nội dung, không dùng mẫu cố định theo doanh nghiệp, trang hoặc tọa độ pixel."""
import re
import unicodedata
from .normalization import monetary_unit

RULES = {
    'net_income_total': ('income_statement', '60', ['Lợi nhuận sau thuế']),
    'cfo': ('cash_flow_statement', '20', ['Lưu chuyển tiền thuần từ hoạt động kinh doanh',
                                       'Tiền thuần từ hoạt động kinh doanh']),
    'cash_equivalents': ('balance_sheet', '110', ['Tiền và các khoản tương đương tiền', 'Tiền và tương đương tiền']),
    'total_assets': ('balance_sheet', '270', ['Tổng tài sản', 'Tổng cộng tài sản']),
    'total_liabilities': ('balance_sheet', '300', ['Nợ phải trả']),
    'total_equity': ('balance_sheet', '400', ['Vốn chủ sở hữu']),
}
TITLES = {
    'balance_sheet': ['Bảng cân đối kế toán', 'Báo cáo tình hình tài chính'],
    'income_statement': ['Báo cáo kết quả hoạt động kinh doanh', 'Báo cáo kết quả kinh doanh'],
    'cash_flow_statement': ['Báo cáo lưu chuyển tiền tệ'],
}


# Chuẩn hóa nhãn để so khớp tên bảng và chỉ tiêu dù khác dấu, chữ hoa hoặc ký tự phân cách.
def norm(text):
    text = unicodedata.normalize('NFD', text.lower().replace('đ', 'd'))
    return ''.join(c for c in text if c.isalnum() and not unicodedata.combining(c))


def center(entry):
    x0, y0, x1, y1 = entry['bbox']
    return (x0 + x1) / 2, (y0 + y1) / 2


def amount(raw):
    # Sáu chỉ tiêu này dùng số tiền nguyên.
    # Chuỗi chưa rõ nghĩa (kể cả dấu gạch ngang) được giữ là thiếu; số trong ngoặc biểu thị giá trị âm, không phải số 0.
    text = raw.strip()
    if not re.fullmatch(r'(?:-?(?:\d+|\d{1,3}(?:[.,]\d{3})+)|\((?:\d+|\d{1,3}(?:[.,]\d{3})+)\))', text):
        return None
    value = int(text.strip('()').replace('.', '').replace(',', ''))
    return -value if text.startswith('(') else value


# Giới hạn vùng tìm tiêu đề, đơn vị và nhãn kỳ ở phần đầu trang để giảm nhầm với dòng dữ liệu.
def header_entries(page):
    return [e for e in page['entries'] if e['bbox'][1] < page['image_height'] * .30]


# Nhận loại bảng từ tiêu đề và loại trang thuyết minh để không lấy số xuất hiện ngoài bảng chính.
def classify(page):
    headers = [norm(e['text']) for e in header_entries(page)]
    if 'noidung' in headers and 'trang' in headers:
        return None
    if any(t.startswith(norm('Thuyết minh')) for t in headers):
        return None
    kinds = [kind for kind, aliases in TITLES.items() if any(t.startswith(norm(a)) for t in headers for a in aliases)]
    return kinds[0] if len(kinds) == 1 else None


# Chỉ chấp nhận một đơn vị rõ ràng ở đầu trang, không đoán hệ số khi thiếu hoặc mâu thuẫn.
def unit(page):
    hits = []
    for e in header_entries(page):
        try:
            value = monetary_unit(e['text'])
        except ValueError:
            return None, []
        if value:
            hits.append((value, e))
    distinct = {v for v, _ in hits}
    return (next(iter(distinct)), [e for _, e in hits]) if len(distinct) == 1 else (None, [])


# Tìm cột hiện tại và so sánh bằng nhãn kỳ rồi kiểm vị trí x đủ tách biệt để chọn số.
def columns(page, kind, year):
    candidates = {'current': [], 'comparative': []}
    for e in header_entries(page):
        text = norm(e['text'])
        if len(text) > 40:
            continue
        current = comparative = False
        if kind == 'balance_sheet':
            current = text in [f'3112{year}', f'3112nam{year}', 'socuoinam', 'cuoinam', 'socuoiky', 'cuoiky']
            comparative = text in [f'11{year}', f'0101{year}', f'3112{year-1}', 'sodaunam', 'daunam', 'sodauky', 'dauky']
            if any('taingay31thang12nam' in norm(h['text']) for h in header_entries(page)):
                current = current or text == str(year)
                comparative = comparative or text == str(year-1)
        else:
            current = text in [str(year), f'nam{year}', 'namnay', 'namhientai']
            comparative = text in [str(year-1), f'nam{year-1}', 'namtruoc']
        if current:
            candidates['current'].append(e)
        if comparative:
            candidates['comparative'].append(e)
    result = {}
    for role, entries in candidates.items():
        if not entries:
            raise ValueError('No ' + role + ' column header')
        xs = [center(e)[0] for e in entries]
        if max(xs) - min(xs) > page['image_width'] * .08:
            raise ValueError('Conflicting ' + role + ' column headers')
        result[role] = {'x': sum(xs) / len(xs), 'entries': entries}
    if abs(result['current']['x'] - result['comparative']['x']) < page['image_width'] * .08:
        raise ValueError('Columns are not spatially distinct')
    return result


# Đối chiếu tên, kỳ, hợp nhất và kiểm toán theo text OCR; khai báo lúc nhập PDF chưa đủ để chấp nhận tài liệu.
def document_context(pages, source):
    text = norm(' '.join(e['text'] for p in pages for e in p['entries']))
    statement_indices = [p.get('pdf_page_index', 0) for p in pages if p.get('image_height') and classify(p) is not None]
    front_limit = min(statement_indices) if statement_indices else 6
    front = [p for p in pages if p.get('pdf_page_index', 0) < front_limit]
    statement_headers = [e for p in pages if p.get('image_height') and classify(p) is not None for e in header_entries(p)]
    issuer_text = norm(' '.join(e['text'] for p in front for e in p['entries'])+' '+
                       ' '.join(e['text'] for e in statement_headers))
    scope_text = norm(' '.join(e['text'] for e in statement_headers)) if statement_headers else issuer_text
    year = source['fiscal_year']
    # Tên ở thuyết minh bên liên quan không đủ nhận diện đơn vị lập báo cáo.
    # Ưu tiên phần đầu chứng từ và tiêu đề các bảng chính để kiểm tên/phạm vi.
    expected_name = re.sub(r'\bctcp\b', 'công ty cổ phần', source['expected_legal_name'], flags=re.I)
    audit_text = ' '.join(e['text'] for p in front
                         if not (p.get('image_height') and {'noidung', 'trang'}.issubset({norm(e['text']) for e in header_entries(p)}))
                         for e in (header_entries(p) if p.get('image_height') else p['entries']))
    checks = {'issuer_name': norm(expected_name) in issuer_text,
              'consolidated': 'hopnhat' in scope_text,
              'audit': 'baocaokiemtoandoclap' in norm(audit_text),
              'annual': bool(re.search(r'(?:chonam(?:taichinh)?|nam(?:taichinh)?ketthuc)(?:ketthuc)?(?:vaongay|ngay|nngay|ngngay)?(?:31thang12|3112)?(?:nam)?'+str(year), issuer_text)),
              'calendar_year': bool(re.search(r'(?:kyketoannam|namtaichinh|namketoan|niendoketoan).{0,180}(?:ngay)?0?1th[a-z]{3}0?1.{0,120}(?:ngay)?31thang12', text))}
    return {'checks': checks, 'verified': all(checks.values())}
