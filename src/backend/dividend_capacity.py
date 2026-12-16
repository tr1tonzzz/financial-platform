"""Khả năng chi trả cổ tức tiền mặt đọc từ BCTC, dùng cho phân tích và so sánh doanh nghiệp.

Tiền chi trả cho chủ sở hữu là dòng 36 BCLCTT (cổ tức, lợi nhuận đã trả cho chủ sở
hữu trong BCTC hợp nhất), đọc bằng cùng bộ đọc của trang Cổ tức. Đây là tiền đã chi
trong năm tài chính, có thể thuộc lợi nhuận năm trước; không thay cho DPS theo năm
lợi nhuận ở trang Cổ tức.
"""
from backend.free_cash_flow import cash_cells
from backend.statement_metrics import outflow_line, ratio

DISTRIBUTION_LABEL = 'Tiền chi trả cổ tức, lợi nhuận cho chủ sở hữu'
CODES = ['distribution', 'cash_payout_ratio', 'distribution_to_free_cash_flow']


def dividend_capacity(report, mode, year):
    """Tiền chi cổ tức của năm và tỷ lệ của nó trên LNST và trên dòng tiền tự do."""
    cells = cash_cells(report, mode, year)
    cells['distribution'] = outflow_line(report, 'distribution', mode, year, DISTRIBUTION_LABEL)
    cells['cash_payout_ratio'] = ratio('Tiền chi cổ tức / LNST', 'distribution', 'net_income_total', cells,
                                       invalid='nonpositive_net_income')
    # Dòng tiền tự do âm nghĩa là cổ tức phải dùng tiền khác (vay, tiền tồn); tỷ lệ
    # trên mẫu số âm đọc ngược chiều nên để trống kèm lý do.
    cells['distribution_to_free_cash_flow'] = ratio('Tiền chi cổ tức / dòng tiền tự do', 'distribution',
                                                    'free_cash_flow', cells, invalid='nonpositive_free_cash_flow')
    return {code: cells[code] for code in CODES}
