"""F02.2/F03.2: doanh thu thuần, lợi nhuận gộp, biên gộp và biên ròng theo năm.

Đọc dòng KQKD bằng cùng bộ đọc với DuPont, nên dùng chung cổng nguồn, kỳ năm
lịch, đơn vị và duyệt. Không suy doanh thu từ dòng khác, không điền số thiếu;
mẫu báo cáo không có dòng (ngân hàng, chứng khoán) giữ ô trống kèm lý do.
"""
from backend.financial_derivations import FACTS
from backend.statement_metrics import ratio, statement_line

# Định nghĩa dòng nguồn: (nhãn, bảng, mã dòng mẫu SSC, đơn vị, các tên dòng được chấp nhận).
# DuPont dùng lại định nghĩa doanh thu ở đây để hai nơi không đọc hai dòng khác nhau.
LINES = {
    'net_revenue': ('Doanh thu thuần', 'income_statement', '10', 'VND', (
        'Doanh thu thuần về bán hàng và cung cấp dịch vụ', 'Doanh thu thuần')),
    'gross_profit': ('Lợi nhuận gộp', 'income_statement', '20', 'VND', (
        'Lợi nhuận gộp về bán hàng và cung cấp dịch vụ', 'Lợi nhuận gộp')),
    'net_income_total': FACTS['net_income_total'],
}
# Biên: (nhãn, tử số, mẫu số). Mẫu số là doanh thu thuần, phải dương; tử số được âm (lỗ gộp/lỗ ròng).
MARGINS = {
    'gross_margin': ('Biên lợi nhuận gộp', 'gross_profit', 'net_revenue'),
    'net_margin': ('Biên lợi nhuận ròng', 'net_income_total', 'net_revenue'),
}
# Thứ tự hàng hiển thị trong bảng và thứ tự mã đưa vào so sánh.
CODES = ['net_revenue', 'gross_profit', *MARGINS]


def profitability(report, mode, year):
    """Các ô tăng trưởng và biên của một doanh nghiệp/năm."""
    lines = {code: statement_line(report, code, mode, year, definition) for code, definition in LINES.items()}
    cells = {code: lines[code] for code in ['net_revenue', 'gross_profit']}
    for code, (label, top, bottom) in MARGINS.items():
        cells[code] = ratio(label, top, bottom, lines, invalid='nonpositive_revenue')
    return cells
