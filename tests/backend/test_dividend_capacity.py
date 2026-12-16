"""Tiền chi cổ tức trên LNST và trên dòng tiền tự do; số giả định, không là số doanh nghiệp thật."""
from decimal import Decimal

from backend.analytics import analyze_reports
from backend.dividend_capacity import CODES, dividend_capacity
from test_free_cash_flow import report as cash_report
from test_profitability import set_line

DISTRIBUTION_LABEL = 'Cổ tức, lợi nhuận đã trả cho chủ sở hữu'


def report(*, distribution='-60', **kwargs):
    r = cash_report(**kwargs)
    if distribution is not None:
        set_line(r, 'cash_flow_indirect', '36', DISTRIBUTION_LABEL, distribution)
    return r


def test_distribution_is_read_as_a_positive_outflow_with_both_ratios():
    cells = dividend_capacity(report(), 'approved', 2025)
    assert list(cells) == CODES
    assert cells['distribution']['value'] == '60' and cells['distribution']['evidence']['row_code'] == '36'
    assert Decimal(cells['cash_payout_ratio']['value']) == Decimal('60')
    # CFO 250 − CAPEX 100 = 150; 60 / 150 = 40 %.
    assert Decimal(cells['distribution_to_free_cash_flow']['value']) == Decimal('40')
    assert cells['distribution_to_free_cash_flow']['operands'] == ['distribution', 'free_cash_flow']


def test_negative_free_cash_flow_or_loss_leaves_the_ratio_blank_with_a_reason():
    cells = dividend_capacity(report(cfo='50', capex='-120'), 'approved', 2025)
    assert cells['distribution_to_free_cash_flow']['value'] is None
    assert cells['distribution_to_free_cash_flow']['reason'] == 'nonpositive_free_cash_flow'
    loss = dividend_capacity(report(profit='-10'), 'approved', 2025)
    assert loss['cash_payout_ratio']['reason'] == 'nonpositive_net_income'


def test_missing_line_or_report_is_not_treated_as_zero():
    missing = dividend_capacity(report(distribution=None), 'approved', 2025)
    assert missing['distribution']['value'] is None and missing['cash_payout_ratio']['value'] is None
    assert dividend_capacity(None, 'approved', 2025)['distribution']['reason'] == 'missing_report'


def test_unapproved_table_shows_as_preview():
    cells = dividend_capacity(report(approved=False), 'preview', 2025)
    assert cells['distribution']['status'] == 'preview'
    assert cells['cash_payout_ratio']['status'] == 'preview'


def test_section_appears_in_company_comparison():
    a, b = report(), report(distribution='-30')
    b.update(ticker='BBB', run_id=2)
    result = analyze_reports([a, b], kind='comparison', baseline='AAA')
    item = result['comparisons'][0]['items']['cash_payout_ratio']
    assert item['sample_count'] == 2
    assert Decimal(item['differences']['BBB']['delta']['value']) == Decimal('-30')
