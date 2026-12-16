"""Ca tổng hợp cho CAPEX và dòng tiền tự do; số giả định, không là số doanh nghiệp thật."""
from decimal import Decimal

from backend.analytics import analyze_reports
from backend.free_cash_flow import CODES, free_cash_flow
from test_profitability import report as base_report, set_line

CAPEX_LABEL = '1. Tiền chi để mua sắm, xây dựng TSCĐ và các tài sản dài hạn khác'


def report(*, cfo='250', capex='-100', profit='100', approved=True, **kwargs):
    """BCLCTT gián tiếp có dòng 20 (CFO) và dòng 21 (CAPEX, số âm vì là tiền chi)."""
    r = base_report(profit=profit, approved=approved, **kwargs)
    set_line(r, 'cash_flow_indirect', '20', 'Lưu chuyển tiền thuần từ hoạt động kinh doanh', cfo)
    if capex is not None:
        set_line(r, 'cash_flow_indirect', '21', CAPEX_LABEL, capex)
    return r


def test_free_cash_flow_subtracts_capex_magnitude_and_keeps_operands():
    cells = free_cash_flow(report(), 'approved', 2025)
    assert list(cells) == CODES
    assert cells['capex']['value'] == '100' and cells['capex']['evidence']['row_code'] == '21'
    fcf = cells['free_cash_flow']
    assert fcf['value'] == '150' and fcf['formula'] == 'cfo − capex'
    assert fcf['operands'] == ['cfo', 'capex'] and fcf['review_status'] == 'approved'
    assert Decimal(cells['free_cash_flow_to_net_income']['value']) == Decimal('1.5')


def test_negative_free_cash_flow_is_kept_but_loss_blocks_the_multiple():
    cells = free_cash_flow(report(cfo='50', capex='-120'), 'approved', 2025)
    assert cells['free_cash_flow']['value'] == '-70'
    assert Decimal(cells['free_cash_flow_to_net_income']['value']) == Decimal('-0.7')
    loss = free_cash_flow(report(profit='-10'), 'approved', 2025)
    assert loss['free_cash_flow_to_net_income']['reason'] == 'nonpositive_net_income'


def test_capex_with_inflow_sign_or_missing_row_is_not_guessed():
    wrong_sign = free_cash_flow(report(capex='100'), 'approved', 2025)
    assert wrong_sign['capex']['reason'] == 'unexpected_outflow_sign'
    assert wrong_sign['free_cash_flow']['reason'] == 'unexpected_outflow_sign'
    missing = free_cash_flow(report(capex=None), 'approved', 2025)
    assert missing['capex']['value'] is None and missing['free_cash_flow']['value'] is None


def test_unapproved_tables_stay_out_of_approved_mode():
    r = report(approved=False)
    assert free_cash_flow(r, 'approved', 2025)['free_cash_flow']['reason'] == 'not_approved'
    preview = free_cash_flow(r, 'preview', 2025)['free_cash_flow']
    assert preview['value'] == '150' and preview['status'] == 'preview'
    assert free_cash_flow(r, 'preview', 2025)['capex']['status'] == 'preview'
    assert free_cash_flow(None, 'approved', 2025)['capex']['reason'] == 'missing_report'


def test_analysis_and_comparison_include_free_cash_flow_rows():
    output = analyze_reports([report(run=1, year=2024, cfo='200', capex='-100'), report(run=2)], 'approved')
    latest = output['series'][0]['points'][1]
    assert latest['changes']['free_cash_flow']['delta']['value'] == '50'
    comparison = analyze_reports([report(), report(ticker='BBB', run=2, cfo='300')], 'approved', 'comparison',
                                 baseline='AAA')
    item = comparison['comparisons'][0]['items']['free_cash_flow']
    assert item['median']['value'] == '175' and item['differences']['BBB']['delta']['value'] == '50'
