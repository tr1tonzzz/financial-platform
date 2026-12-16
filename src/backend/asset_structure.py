"""F02.3: cơ cấu tài sản cuối năm và khả năng thanh toán nhanh.

Tỷ trọng cho biết tài sản đang nằm ở đâu (phải thu, tồn kho, tài sản cố định,
dự án dở dang), không cho biết các khoản này thu hồi hay tạo ra tiền khi nào.
Mọi dòng đọc theo mã BCĐKT và tên mục lớn; không cộng dòng con để thay mục thiếu.
"""
from backend.extraction.parser import RULES
from backend.financial_position import LINES as POSITION_LINES
from backend.metrics import DEFINITIONS
from backend.statement_metrics import ratio, statement_line, total

LINES = {
    'short_term_receivables': ('Các khoản phải thu ngắn hạn', 'balance_sheet', '130', 'VND', (
        'Các khoản phải thu ngắn hạn', 'Phải thu ngắn hạn')),
    'inventories': ('Hàng tồn kho', 'balance_sheet', '140', 'VND', ('Hàng tồn kho',)),
    'fixed_assets': ('Tài sản cố định', 'balance_sheet', '220', 'VND', ('Tài sản cố định',)),
    'construction_in_progress': ('Tài sản dở dang dài hạn', 'balance_sheet', '240', 'VND', (
        'Tài sản dở dang dài hạn',)),
    **{code: POSITION_LINES[code] for code in ['current_assets', 'current_liabilities']},
    # Tổng tài sản đọc cùng định nghĩa dòng với chỉ tiêu nền.
    'total_assets': (DEFINITIONS['total_assets'][0], RULES['total_assets'][0], RULES['total_assets'][1], 'VND',
                     RULES['total_assets'][2]),
}
SHARES = {
    'receivables_to_assets': ('Phải thu ngắn hạn / Tổng tài sản', 'short_term_receivables'),
    'inventories_to_assets': ('Hàng tồn kho / Tổng tài sản', 'inventories'),
    'fixed_assets_to_assets': ('Tài sản cố định / Tổng tài sản', 'fixed_assets'),
    'construction_to_assets': ('Tài sản dở dang dài hạn / Tổng tài sản', 'construction_in_progress'),
}
CODES = [*SHARES, 'quick_ratio']


def asset_structure(report, mode, year):
    """Tỷ trọng các nhóm tài sản và hệ số thanh toán nhanh của một doanh nghiệp/năm."""
    cells = {code: statement_line(report, code, mode, year, definition) for code, definition in LINES.items()}
    for code, (label, line) in SHARES.items():
        cells[code] = ratio(label, line, 'total_assets', cells)
    # Thanh toán nhanh bỏ tồn kho vì đây là tài sản ngắn hạn chậm đổi thành tiền nhất.
    cells['quick_assets'] = total('Tài sản ngắn hạn − Hàng tồn kho', ['current_assets', 'inventories'], cells,
                                  signs=[1, -1])
    cells['quick_ratio'] = ratio('Thanh toán nhanh ((TSNH − hàng tồn kho) / Nợ ngắn hạn)', 'quick_assets',
                                 'current_liabilities', cells, unit='multiple')
    return {code: cells[code] for code in CODES}
