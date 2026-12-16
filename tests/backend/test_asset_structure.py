"""Ca tổng hợp cho cơ cấu tài sản và thanh toán nhanh; số giả định, không là số doanh nghiệp thật."""
from decimal import Decimal

from backend.analytics import analyze_reports
from backend.asset_structure import CODES, asset_structure
from test_financial_position import report as position_report
from test_profitability import set_line

# Tổng tài sản của bản gốc là 1000 (dòng 270); tài sản ngắn hạn 600, nợ ngắn hạn 400.
LINES = {'130': 'III. Các khoản phải thu ngắn hạn', '140': 'IV. Hàng tồn kho', '220': 'II.Tài sản cố định',
         '240': 'IV. Tài sản dở dang dài hạn'}


def report(values=None, skip=(), **kwargs):
    r = position_report(**kwargs)
    values = {'130': '150', '140': '200', '220': '250', '240': '50', **(values or {})}
    for code, label in LINES.items():
        if code not in skip:
            set_line(r, 'balance_sheet', code, label, values[code])
    return r


def test_shares_of_total_assets_and_quick_ratio_come_from_balance_sheet_lines():
    cells = asset_structure(report(), 'approved', 2025)
    assert list(cells) == CODES
    assert [Decimal(cells[c]['value']) for c in ['receivables_to_assets', 'inventories_to_assets',
                                                 'fixed_assets_to_assets', 'construction_to_assets']] == [15, 20, 25, 5]
    share = cells['inventories_to_assets']
    assert share['operands'] == ['inventories', 'total_assets'] and share['review_status'] == 'approved'
    # (600 − 200) / 400 = 1 lần.
    assert Decimal(cells['quick_ratio']['value']) == 1
    assert cells['quick_ratio']['operands'] == ['quick_assets', 'current_liabilities']


def test_missing_inventory_line_is_not_counted_as_zero():
    cells = asset_structure(report(skip=('140',)), 'approved', 2025)
    assert cells['inventories_to_assets']['reason'] == 'missing_financial_row'
    assert cells['quick_ratio']['value'] is None
    assert Decimal(cells['fixed_assets_to_assets']['value']) == 25


def test_unapproved_tables_only_show_in_preview():
    r = report(approved=False)
    assert asset_structure(r, 'approved', 2025)['quick_ratio']['reason'] == 'not_approved'
    assert asset_structure(r, 'preview', 2025)['receivables_to_assets']['status'] == 'preview'


def test_analysis_tracks_share_change_between_years():
    output = analyze_reports([report(run=1, year=2024, values={'140': '100'}), report(run=2)], 'approved')
    change = output['series'][0]['points'][1]['changes']['inventories_to_assets']
    assert Decimal(change['delta']['value']) == 10
