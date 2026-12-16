"""F02.3: thanh khoản ngắn hạn, nợ vay và khả năng trả lãi vay theo năm.

Nợ vay chỉ gồm vay và nợ thuê tài chính (dòng 320, 338 BCĐKT), không dùng tổng nợ
phải trả vì nợ phải trả còn gồm phải trả người bán, người mua trả trước... Tỷ số chỉ
mô tả số dư cuối năm, không chứng minh khoản phải thu/tồn kho sẽ đổi thành tiền đúng hạn.
"""
from backend.extraction.parser import RULES
from backend.metrics import DEFINITIONS
from backend.statement_metrics import ratio, statement_line, total

LINES = {
    'current_assets': ('Tài sản ngắn hạn', 'balance_sheet', '100', 'VND', ('Tài sản ngắn hạn',)),
    'current_liabilities': ('Nợ ngắn hạn', 'balance_sheet', '310', 'VND', ('Nợ ngắn hạn',)),
    'short_term_borrowings': ('Vay và nợ thuê tài chính ngắn hạn', 'balance_sheet', '320', 'VND', (
        'Vay và nợ thuê tài chính ngắn hạn',)),
    'long_term_borrowings': ('Vay và nợ thuê tài chính dài hạn', 'balance_sheet', '338', 'VND', (
        'Vay và nợ thuê tài chính dài hạn',)),
    # Dòng 120 gồm tiền gửi có kỳ hạn và chứng khoán kinh doanh; được trừ khi tính nợ vay ròng
    # vì nhiều doanh nghiệp giữ tiền nhàn rỗi ở đây thay vì "tiền và tương đương tiền".
    'short_term_investments': ('Đầu tư tài chính ngắn hạn', 'balance_sheet', '120', 'VND', (
        'Các khoản đầu tư tài chính ngắn hạn', 'Đầu tư tài chính ngắn hạn')),
    'interest_expense': ('Chi phí lãi vay', 'income_statement', '23', 'VND', (
        'Trong đó: Chi phí lãi vay', 'Chi phí lãi vay')),
    'profit_before_tax': ('Lợi nhuận kế toán trước thuế', 'income_statement', '50', 'VND', (
        'Tổng lợi nhuận kế toán trước thuế', 'Lợi nhuận trước thuế')),
    # Tiền và vốn chủ sở hữu đọc cùng định nghĩa dòng với sáu chỉ tiêu nền.
    **{code: (DEFINITIONS[code][0], RULES[code][0], RULES[code][1], 'VND', RULES[code][2])
       for code in ['cash_equivalents', 'total_equity']},
}
CODES = ['current_ratio', 'total_borrowings', 'net_debt', 'borrowings_to_equity', 'interest_coverage']


def financial_position(report, mode, year):
    """Các ô thanh khoản, nợ vay và trả lãi của một doanh nghiệp/năm."""
    cells = {code: statement_line(report, code, mode, year, definition) for code, definition in LINES.items()}
    cells['current_ratio'] = ratio('Tài sản ngắn hạn / Nợ ngắn hạn', 'current_assets', 'current_liabilities',
                                   cells, unit='multiple')
    cells['total_borrowings'] = total('Nợ vay (ngắn + dài hạn)', ['short_term_borrowings', 'long_term_borrowings'],
                                      cells)
    # Âm nghĩa là tiền và đầu tư ngắn hạn nhiều hơn nợ vay (tiền ròng); giữ dấu, không đổi thành 0.
    cells['net_debt'] = total('Nợ vay ròng (trừ tiền và đầu tư tài chính ngắn hạn)',
                              ['total_borrowings', 'cash_equivalents', 'short_term_investments'], cells,
                              signs=[1, -1, -1])
    cells['borrowings_to_equity'] = ratio('Nợ vay / Vốn chủ sở hữu', 'total_borrowings', 'total_equity', cells,
                                          unit='multiple', invalid='nonpositive_equity')
    # EBIT xấp xỉ = LNTT + chi phí lãi vay; không cộng lại các khoản chi phí tài chính khác.
    cells['ebit'] = total('LNTT + chi phí lãi vay (EBIT)', ['profit_before_tax', 'interest_expense'], cells)
    cells['interest_coverage'] = ratio('Khả năng trả lãi (EBIT / chi phí lãi vay)', 'ebit', 'interest_expense',
                                       cells, unit='multiple', invalid='no_interest_expense')
    return {code: cells[code] for code in CODES}
