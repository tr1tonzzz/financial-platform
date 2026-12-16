"""F02.4: dòng tiền tự do giản đơn và mức chuyển lợi nhuận thành tiền sau chi đầu tư.

Dòng tiền tự do ở đây = CFO − CAPEX, với CAPEX là tiền chi mua sắm, xây dựng TSCĐ
và tài sản dài hạn khác (dòng 21 BCLCTT), đọc bằng cùng bộ đọc của phân tích cổ tức.
Không trừ tiền thu thanh lý và không phải FCFF/FCFE: không điều chỉnh lãi vay,
vay nợ hay lợi ích không kiểm soát.
"""
from backend.financial_derivations import FACTS
from backend.statement_metrics import outflow_line, ratio, statement_line, total

LINES = {code: FACTS[code] for code in ['cfo', 'net_income_total']}
CAPEX_LABEL = 'Chi mua sắm TSCĐ (CAPEX)'
CODES = ['capex', 'free_cash_flow', 'free_cash_flow_to_net_income']


def cash_cells(report, mode, year):
    """CFO, LNST, CAPEX và dòng tiền tự do của một năm; nhóm khả năng chi trả cổ tức dùng lại."""
    cells = {code: statement_line(report, code, mode, year, definition) for code, definition in LINES.items()}
    cells['capex'] = outflow_line(report, 'capex', mode, year, CAPEX_LABEL)
    cells['free_cash_flow'] = total('Dòng tiền tự do (CFO − CAPEX)', ['cfo', 'capex'], cells, signs=[1, -1])
    return cells


def free_cash_flow(report, mode, year):
    """Các ô CAPEX, dòng tiền tự do và tiền tự do / LNST của một doanh nghiệp/năm."""
    cells = cash_cells(report, mode, year)
    # Chỉ chia khi LNST dương: chia cho lỗ cho tỷ số âm khó đọc ngược chiều.
    cells['free_cash_flow_to_net_income'] = ratio('Dòng tiền tự do / LNST', 'free_cash_flow', 'net_income_total',
                                                  cells, unit='multiple', invalid='nonpositive_net_income')
    return {code: cells[code] for code in CODES}
