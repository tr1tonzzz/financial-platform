"""Ca tổng hợp kiểm phân rã, dữ liệu nguồn và cổng duyệt; không là số chuẩn doanh nghiệp."""
from copy import deepcopy
from decimal import Decimal, localcontext
from fractions import Fraction
from itertools import permutations

import pytest

from backend.analytics import analyze_reports
from backend.dupont import FACTORS, compare_roe, shapley_contributions
from backend.extraction.statements import parse_statements
from test_analytics import report as core_report
from test_ssc_statements import fixture_payload


def report(ticker='AAA', run=1, *, profit='100', revenue='1000', assets=('1000', '1000'),
           equity=('500', '500'), approved=True, unit='VND', year=2025):
    payload = fixture_payload(unit=unit)
    payload['ticker'] = ticker
    payload['fiscal_year'] = year
    for row in payload['tables']['BCDKT']['rows']:
        if row['code'] == '270': row['cells'] = list(assets)
        if row['code'] == '400': row.update(label='D.VỐN CHỦ SỞ HỮU', cells=list(equity))
    income = payload['tables']['KQKD']['rows']
    income[0]['cells'] = [profit, '0']
    income.append({'position': len(income), 'code': '10',
                   'label': '3. Doanh thu thuần về bán hàng và cung cấp dịch vụ (10 = 01 - 02)',
                   'note': '', 'cells': [revenue, '0']})
    _, tables, processing = parse_statements(payload)
    for table in tables:
        table['review_status'] = 'approved' if approved else 'pending_review'
        for row in table['lines']:
            row['reviewed_cells'] = list(row['cells']) if approved else None
    r = core_report(ticker, year=year, run=run)
    r.update(source={'context_status': 'verified_ssc_form', 'url': 'https://example.invalid/ssc'},
             dataset_approved=approved, dataset_review={'id': 7, 'decision': 'approved'} if approved else None,
             statements=tables, processing=processing)
    return r


def model(a=None, b=None, mode='approved', years=None, baseline='AAA'):
    return compare_roe([a or report(), b or report('BBB', 2, profit='200')], mode, years or [2025], baseline)


def point(result, ticker='AAA', index=0):
    return next(p for p in result['periods'][index]['profiles'] if p['ticker'] == ticker)


def test_averages_use_two_instants_in_the_selected_report_and_keep_provenance():
    r = report(assets=('2000', '1000'), equity=('1000', '500'))
    original = deepcopy(r)
    output = model(r)
    p = point(output)
    assert p['averages']['average_assets']['value'] == '1500'
    assert p['averages']['average_equity']['value'] == '750'
    with localcontext() as context:
        context.prec = 64
        assert Decimal(p['roe']['value']) == Decimal(10000) / 750
    opening = p['inputs']['assets_open']
    assert opening['source_column_role'] == 'comparative' and opening['fiscal_year'] == 2024
    assert opening['evidence']['columns'][0]['as_of_date'] == '2024-12-31'
    assert opening['evidence']['columns'][0]['raw_value'] == '1000'
    assert opening['evidence']['source_sha256'] == r['sha256']
    assert opening['review_revision'] == 7 and p['status'] == 'available'
    assert r == original


def test_rdp_opening_balance_uses_selected_approved_prior_year_and_exposes_restatement_difference():
    from backend.dupont import analyze_roe

    current = report(run=2, assets=('2000', '1100'), equity=('1000', '550'))
    current.update(pipeline='rdp_json_statements_v1', source={'operator_confirmation': {'report_review_id': 7}})
    previous = report(run=1, year=2024, assets=('1000', '900'), equity=('500', '450'))
    balance = next(t for t in current['statements'] if t['statement_type'] == 'balance_sheet')
    columns = balance['columns']
    profile = analyze_roe([previous, current], 'approved', [2025])['profiles'][0]
    assert profile['inputs']['assets_open']['run_id'] == 2
    assert profile['opening_reconciliation']['assets_open']['difference']['value'] == '100'
    balance['columns'] = [c for c in columns if c['column_role'] == 'current']
    profile = analyze_roe([previous, current], 'approved', [2025])['profiles'][0]
    assert profile['averages']['average_assets']['value'] == '1500'
    assert profile['inputs']['assets_open']['run_id'] == 1
    assert profile['inputs']['assets_open']['opening_basis'] == 'previous_approved_report'
    previous['dataset_approved'] = False
    assert analyze_roe([previous, current], 'approved', [2025])['profiles'][0]['roe']['value'] is None


def test_one_factor_change_has_no_spurious_contributions_and_delta_is_in_points():
    output = model()
    pair = output['periods'][0]['comparisons'][0]
    assert pair['difference']['value'] == '20'
    assert {k: v['value'] for k, v in pair['contributions'].items()} == {
        'net_margin': '20', 'asset_turnover': '0', 'equity_multiplier': '0'}
    assert pair['reconciliation'] == {'status': 'matched', 'exact_residual': '0'}


@pytest.mark.parametrize('profit', ['0', '-100'])
def test_zero_and_losses_remain_numeric_and_reversing_baseline_reverses_effects(profit):
    a, b = report(profit=profit), report('BBB', 2, revenue='1200', assets=('1300', '900'), equity=('800', '500'))
    forward = model(a, b)['periods'][0]['comparisons'][0]
    reverse = model(a, b, baseline='BBB')['periods'][0]['comparisons'][0]
    assert forward['status'] == 'available'
    assert Decimal(forward['difference']['value']) == Decimal(reverse['difference']['value']).copy_negate()
    for code in FACTORS:
        assert Decimal(forward['contributions'][code]['value']) == Decimal(reverse['contributions'][code]['value']).copy_negate()


def test_shapley_is_order_independent_exact_and_conserves_large_small_and_signed_inputs():
    base = dict(zip(FACTORS, [Fraction(-1, 37), Fraction(2001, 317), Fraction(71, 13)]))
    target = dict(zip(FACTORS, [Fraction(10**25, 10**27 + 7), Fraction(17, 31), Fraction(11, 7)]))
    expected = shapley_contributions(base, target)
    for order in permutations(FACTORS):
        assert shapley_contributions({k: base[k] for k in order}, {k: target[k] for k in order}) == expected
    assert sum(expected.values()) == Fraction(10**25, 10**27+7)*Fraction(17,31)*Fraction(11,7) - Fraction(-1,37)*Fraction(2001,317)*Fraction(71,13)


@pytest.mark.parametrize('field,values,reason', [
    ('equity', ('0', '500'), 'nonpositive_equity'), ('equity', ('500', '-500'), 'nonpositive_equity'),
    ('assets', ('1000', '0'), 'nonpositive_assets'), ('assets', ('-1', '1000'), 'nonpositive_assets'),
    ('revenue', '0', 'nonpositive_revenue'), ('revenue', '-100', 'nonpositive_revenue'),
])
def test_nonpositive_comparison_bases_block_decomposition(field, values, reason):
    output = model(report(**{field: values}))
    assert output['periods'][0]['comparisons'][0]['difference']['value'] is None
    assert reason in {b['reason'] for b in point(output)['blockers']}


@pytest.mark.parametrize('defect,reason', [
    ('missing_open', 'empty_financial_cell'), ('wrong_date', 'incompatible_period'),
    ('wrong_unit', 'incompatible_unit'), ('quarterly', 'incompatible_period'),
    ('duplicate_revenue', 'ambiguous_financial_row'), ('wrong_label', 'unresolved_line_definition'),
    ('invalid_cell', 'invalid_financial_cell'), ('rejected_table', 'rejected'),
])
def test_source_defects_cannot_be_filled_by_current_values_or_other_metrics(defect, reason):
    r = report()
    balance = next(s for s in r['statements'] if s['statement_type'] == 'balance_sheet')
    income = next(s for s in r['statements'] if s['statement_type'] == 'income_statement')
    revenue = next(row for row in income['lines'] if row['code'] == '10')
    if defect == 'missing_open':
        next(row for row in balance['lines'] if row['code'] == '400')['reviewed_cells'][1] = ''
    elif defect == 'wrong_date': balance['columns'][1]['as_of_date'] = '2024-06-30'
    elif defect == 'wrong_unit': balance['metadata']['unit_evidence']['unit'] = 'unknown'
    elif defect == 'quarterly': income['columns'][0]['period_start'] = '2025-10-01'
    elif defect == 'duplicate_revenue': income['lines'].append(deepcopy(revenue))
    elif defect == 'wrong_label': revenue['label'] = 'Doanh thu tài chính'
    elif defect == 'invalid_cell': revenue['reviewed_cells'][0] = 'abc'
    elif defect == 'rejected_table': income['review_status'] = 'rejected'
    output = model(r)
    assert output['periods'][0]['comparisons'][0]['status'] == 'unavailable'
    assert reason in {b['reason'] for b in point(output)['blockers']}


def test_full_table_approval_is_required_even_when_six_core_metrics_were_approved():
    r = report(approved=False)
    assert all(m['review_status'] == 'approved' for m in r['metrics'])
    assert point(model(r))['roe']['value'] is None
    preview = model(r, mode='preview')
    assert point(preview)['roe']['value'] == '20' and point(preview)['status'] == 'preview'
    assert preview['periods'][0]['comparisons'][0]['status'] == 'preview'
    r['dataset_review'] = {'decision': 'rejected'}
    assert point(model(r, mode='preview'))['roe']['reason'] == 'rejected'


def test_corrections_are_read_from_the_approved_table_and_missing_years_stay_missing():
    r = report()
    income = next(s for s in r['statements'] if s['statement_type'] == 'income_statement')
    next(row for row in income['lines'] if row['code'] == '10')['reviewed_cells'][0] = '2000'
    p = point(model(r))
    assert p['factors']['net_margin']['value'] == '5'
    assert p['inputs']['revenue']['evidence']['columns'][0]['raw_value'] == '1000'
    assert p['inputs']['revenue']['evidence']['columns'][0]['used_value'] == '2000'
    output = model(r, years=[2024, 2025, 2026])
    assert all(point(output, index=i)['roe']['reason'] == 'missing_report' for i in [0, 2])


def test_api_payload_and_snapshot_include_decomposition_but_single_company_flow_stays_unchanged():
    reports = [report(), report('BBB', 2, revenue='1200')]
    output = analyze_reports(reports, kind='comparison', baseline='AAA')
    assert output['roe_comparison']['formula_version'].startswith('dupont-')
    original = output['snapshot_id']
    balance = reports[1]['statements'][0]
    next(r for r in balance['lines'] if r['code'] == '400')['reviewed_cells'][1] = '400'
    assert analyze_reports(reports, kind='comparison', baseline='AAA')['snapshot_id'] != original
    assert 'roe_comparison' not in analyze_reports([reports[0]])


def test_multiple_targets_share_the_selected_baseline_without_mixing_reports():
    reports = [report(), report('BBB', 2, profit='200'), report('CCC', 3, profit='0')]
    result = analyze_reports(reports, kind='comparison', baseline='BBB')
    pairs = result['roe_comparison']['periods'][0]['comparisons']
    assert {p['ticker']: p['difference']['value'] for p in pairs} == {'AAA': '-20', 'CCC': '-40'}
    assert all(p['baseline'] == 'BBB' and p['status'] == 'available' for p in pairs)
    from backend.analytics import MAX_COMPARISON_COMPANIES
    too_many = [report(f'SYN{i}', i + 1) for i in range(MAX_COMPARISON_COMPANIES + 1)]
    with pytest.raises(ValueError, match=f'2 đến {MAX_COMPARISON_COMPANIES}'):
        analyze_reports(too_many, kind='comparison', baseline='SYN0')


@pytest.mark.parametrize('mode,approved', [('approved', True), ('approved', False), ('preview', False)])
def test_single_company_and_comparison_use_identical_roe_profiles_and_review_gates(mode, approved):
    r = report(approved=approved)
    before = deepcopy(r)
    analysis = analyze_reports([r], mode=mode)
    comparison = model(r, mode=mode)
    profile = analysis['roe_analysis']['profiles'][0]
    assert profile == point(comparison)
    assert analysis['series'][0]['points'][0]['ratios']['roe'] == profile['roe']
    assert (profile['roe']['value'] is None) == (mode == 'approved' and not approved)
    assert profile['roe']['operand_labels'] == {'profit': 'LNST hợp nhất trong năm', 'average_equity': 'Vốn chủ sở hữu bình quân đầu–cuối năm'}
    assert r == before


def test_annual_roe_changes_use_points_and_missing_reports_never_borrow_comparative_balances():
    previous = report(run=2, year=2024)
    current = report(profit='200')
    output = analyze_reports([previous, current])
    points = output['series'][0]['points']
    assert [p['ratios']['roe']['value'] for p in points] == ['20', '40']
    assert points[1]['changes']['roe']['delta']['value'] == '20'
    assert points[1]['changes']['roe']['growth']['value'] == '100'
    assert points[1]['ratios']['roe']['unit'] == 'percent'
    gap = analyze_reports([current], requested_years=[2023, 2024, 2025])
    assert all(p['roe']['reason'] == 'missing_report' for p in gap['roe_analysis']['profiles'][:2])
    assert gap['series'][0]['points'][-1]['changes']['roe']['delta']['reason'] == 'missing_previous_year'


@pytest.mark.parametrize('profit', ['0', '-100'])
def test_single_roe_keeps_zero_and_losses_without_inventing_growth_from_nonpositive_base(profit):
    output = analyze_reports([report(run=2, year=2024, profit=profit), report()])
    points = output['series'][0]['points']
    assert points[0]['ratios']['roe']['value'] == ('0' if profit == '0' else '-20')
    assert points[1]['changes']['roe']['growth']['reason'] == 'nonpositive_denominator'
    assert points[1]['changes']['roe']['delta']['value'] is not None


def test_missing_revenue_blocks_only_dependent_factors_while_roe_has_its_own_inputs():
    r = report()
    income = next(t for t in r['statements'] if t['statement_type'] == 'income_statement')
    income['lines'] = [line for line in income['lines'] if line['code'] != '10']
    output = analyze_reports([r])
    profile = output['roe_analysis']['profiles'][0]
    assert profile['roe']['value'] == '20'
    assert profile['factors']['net_margin']['value'] is None
    assert profile['factors']['asset_turnover']['value'] is None
    assert profile['factors']['equity_multiplier']['value'] == '2'
    assert profile['status'] == 'unavailable'


def test_roe_analysis_snapshot_tracks_opening_equity_corrections_without_mutating_old_result():
    r = report()
    first = analyze_reports([r])
    balance = next(t for t in r['statements'] if t['statement_type'] == 'balance_sheet')
    next(line for line in balance['lines'] if line['code'] == '400')['reviewed_cells'][1] = '300'
    second = analyze_reports([r])
    assert first['roe_analysis']['profiles'][0]['roe']['value'] == '20'
    assert second['roe_analysis']['profiles'][0]['roe']['value'] == '25'
    assert first['snapshot_id'] != second['snapshot_id']
    proof = second['roe_analysis']['profiles'][0]['inputs']['equity_open']['evidence']['columns'][0]
    assert proof['raw_value'] == '500' and proof['used_value'] == '300'
