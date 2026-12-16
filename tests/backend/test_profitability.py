"""Ca tổng hợp cho doanh thu, lợi nhuận gộp và biên; số giả định, không là số doanh nghiệp thật."""
from copy import deepcopy
from decimal import Decimal

from backend.analytics import analyze_reports
from backend.profitability import CODES, profitability
from test_dupont import report as dupont_report


def set_line(r, statement_type, code, label, value):
    """Đặt số năm hiện tại cho một dòng; thêm dòng (chép cấu trúc dòng đầu bảng) nếu chưa có."""
    table = next(t for t in r['statements'] if t['statement_type'] == statement_type)
    row = next((line for line in table['lines'] if line['code'] == code), None)
    if row is None:
        row = deepcopy(table['lines'][0])
        row.update(position=len(table['lines']), code=code, label=label)
        table['lines'].append(row)
    row['cells'] = [value, '0']
    row['reviewed_cells'] = [value, '0'] if r['dataset_approved'] else None


def report(ticker='AAA', run=1, *, revenue='1000', gross='300', profit='100', year=2025, approved=True,
           gross_row=True):
    """Bản SSC tổng hợp có dòng 10 (doanh thu thuần) và, nếu chọn, dòng 20 (lợi nhuận gộp)."""
    r = dupont_report(ticker, run, revenue=revenue, profit=profit, year=year, approved=approved)
    if gross_row:
        set_line(r, 'income_statement', '20', '5. Lợi nhuận gộp về bán hàng và cung cấp dịch vụ(20=10-11)', gross)
    return r


def test_margins_use_revenue_line_and_keep_source_evidence():
    r = report()
    cells = profitability(r, 'approved', 2025)
    assert list(cells) == CODES
    assert cells['net_revenue']['value'] == '1000'
    assert cells['net_revenue']['evidence']['row_code'] == '10'
    assert cells['gross_profit']['evidence']['row_code'] == '20'
    assert Decimal(cells['gross_margin']['value']) == 30
    assert Decimal(cells['net_margin']['value']) == 10
    margin = cells['gross_margin']
    assert margin['status'] == 'available' and margin['review_status'] == 'approved'
    assert margin['operands'] == ['gross_profit', 'net_revenue'] and margin['unit'] == 'percent'
    assert margin['operand_labels'] == {'gross_profit': 'Lợi nhuận gộp', 'net_revenue': 'Doanh thu thuần'}


def test_gross_loss_is_kept_but_nonpositive_revenue_blocks_margins():
    loss = profitability(report(gross='-50'), 'approved', 2025)
    assert Decimal(loss['gross_margin']['value']) == -5
    zero = profitability(report(revenue='0'), 'approved', 2025)
    assert zero['net_revenue']['value'] == '0'
    assert zero['gross_margin']['reason'] == zero['net_margin']['reason'] == 'nonpositive_revenue'


def test_template_without_gross_profit_row_keeps_reason_and_still_gives_net_margin():
    cells = profitability(report(gross_row=False), 'approved', 2025)
    assert cells['gross_profit']['value'] is None
    assert cells['gross_profit']['reason'] == 'missing_financial_row'
    assert cells['gross_margin']['reason'] == 'missing_financial_row'
    assert Decimal(cells['net_margin']['value']) == 10


def test_unapproved_dataset_is_blocked_in_approved_mode_and_marked_preview_otherwise():
    r = report(approved=False)
    approved = profitability(r, 'approved', 2025)
    assert approved['net_revenue']['reason'] == 'not_approved'
    assert approved['gross_margin']['value'] is None
    preview = profitability(r, 'preview', 2025)
    assert preview['net_revenue']['value'] == '1000'
    assert preview['gross_margin']['status'] == 'preview'
    assert preview['gross_margin']['review_status'] == 'source_unreviewed'
    assert profitability(None, 'approved', 2025)['net_revenue']['reason'] == 'missing_report'


def test_analysis_adds_growth_and_margin_change_against_previous_year():
    output = analyze_reports([report(run=1, year=2024, revenue='800', gross='200', profit='80'),
                              report(run=2, year=2025)], 'approved')
    first, second = output['series'][0]['points']
    assert first['changes']['net_revenue']['growth']['reason'] == 'missing_previous_year'
    assert second['changes']['net_revenue']['delta']['value'] == '200'
    assert Decimal(second['changes']['net_revenue']['growth']['value']) == 25
    assert Decimal(second['changes']['gross_profit']['growth']['value']) == 50
    # Biên gộp 25 % → 30 %: thay đổi 5 điểm %.
    assert Decimal(second['changes']['gross_margin']['delta']['value']) == 5
    assert list(second['ratios'])[:4] == CODES


def test_missing_year_breaks_growth_instead_of_skipping_to_older_year():
    output = analyze_reports([report(run=1, year=2023, revenue='500'), report(run=2, year=2025)], 'approved',
                             requested_years=[2023, 2024, 2025])
    gap, latest = output['series'][0]['points'][1:]
    assert gap['ratios']['net_revenue']['reason'] == 'missing_report'
    assert latest['changes']['net_revenue']['growth']['reason'] == 'missing_previous_year'


def test_comparison_includes_margins_with_median_and_baseline_difference():
    output = analyze_reports([report('AAA', 1), report('BBB', 2, revenue='2000', gross='400', profit='100')],
                             'approved', 'comparison', baseline='AAA')
    items = output['comparisons'][0]['items']
    assert set(CODES) <= set(items)
    gross = items['gross_margin']
    assert gross['sample_count'] == 2
    assert Decimal(gross['median']['value']) == 25
    assert Decimal(gross['differences']['BBB']['delta']['value']) == -10
