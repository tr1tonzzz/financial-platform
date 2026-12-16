"""Đầu vào tổng hợp để kiểm công thức; không là bộ số chuẩn của doanh nghiệp."""
from copy import deepcopy
from decimal import Decimal, localcontext

import pytest

from backend.dividends import analyze_dividends, basic_eps
from backend.financial_derivations import FACTS, financial_inputs
from test_dividends import eps_report
from test_dividend_history import ledger
from test_dividend_history import html
from backend.extraction.dividends import parse_notice
from backend.extraction.statements import parse_statements
from test_ssc_statements import fixture_payload
from test_reviews import review_db


def add_fact(report, code, current, comparative=None):
    _, kind, row_code, unit, aliases = FACTS[code]
    kind = 'cash_flow_' + report['processing']['cash_flow_method'] if kind == 'cash_flow' else kind
    table = next(s for s in report['statements'] if s['statement_type'] == kind)
    position = len(table['lines'])
    table['lines'].append({'position': position, 'code': row_code or f'NOTE{position}',
                          'label': aliases[0], 'unit_kind': 'shares' if unit == 'shares' else 'unspecified',
                          'cells': [str(current), str(current if comparative is None else comparative)],
                          'reviewed_cells': [str(current), str(current if comparative is None else comparative)]})
    return table['lines'][-1]


def complete_report(*, approved=True, reported='10'):
    r = eps_report(value=reported, approved=approved)
    for code, value in [('net_income_total', '1200'), ('net_income_parent', '1100'),
                        ('net_income_noncontrolling', '100'), ('eps_total_deductions', '100'),
                        ('weighted_average_ordinary_shares', '100')]:
        add_fact(r, code, value)
    return r


@pytest.mark.parametrize('unit,multiplier', [('VND', 1), ('nghìn đồng', 1000)])
@pytest.mark.parametrize('numerator', ['eps_earnings', 'eps_total_deductions'])
@pytest.mark.parametrize('share_label', FACTS['weighted_average_ordinary_shares'][4])
def test_eps_calculation_from_parsed_tables_keeps_money_and_share_dimensions(unit, multiplier, numerator, share_label):
    """Đi qua parser thật: không tự gán unit_kind đúng như fixture add_fact."""
    payload = fixture_payload(unit=unit)
    payload['ticker'] = 'SYN'
    income = payload['tables']['KQKD']
    income['rows'][1]['cells'] = ['', '']
    rows = [(None, FACTS[numerator][4][0], '750' if numerator == 'eps_earnings' else '50'),
            (None, share_label, '100')]
    if numerator == 'eps_total_deductions':
        rows.append(('61', FACTS['net_income_parent'][4][0], '800'))
    for code, label, value in rows:
        position = len(income['rows'])
        income['rows'].append({'position': position, 'code': code or f'NOTE{position}',
                              'label': label, 'note': '', 'cells': [value, '0']})
    before = deepcopy(payload)
    _, statements, processing = parse_statements(payload)
    report = eps_report(approved=False, value='')
    report.update(statements=statements, processing=processing)
    eps = basic_eps(report, 'preview')
    assert Decimal(eps['value']) == Decimal('7.5') * multiplier
    assert eps['value_origin'] == 'calculated' and eps['status'] == 'preview'
    inputs = eps['financial_inputs']
    assert inputs[numerator]['unit'] == 'VND'
    assert inputs['weighted_average_ordinary_shares']['value'] == '100'
    assert inputs['weighted_average_ordinary_shares']['unit'] == 'shares'
    assert inputs['weighted_average_ordinary_shares']['evidence']['row_label'] == share_label
    assert payload == before


def test_a_populated_eps_with_unconfirmed_unit_is_not_replaced_by_a_calculation():
    report = complete_report(reported='10')
    report['statements'][-1]['metadata']['unit_evidence']['unit'] = 'nghìn đồng'
    eps = basic_eps(report, 'approved')
    assert eps['value'] is None and eps['reason'] == 'eps_unit_not_confirmed'
    assert eps['calculation']['value'] == '10000'
    assert eps['value_origin'] == 'reported'


def test_reading_old_unit_metadata_does_not_change_stored_source_or_approve_inputs(review_db, tmp_path):
    """Lượt cũ có metadata sai vẫn đọc đúng đơn vị; mọi ô/duyệt được giữ nguyên."""
    from backend.api.service import ReportReader
    from backend.storage.repository import persist, read_statements
    sessions, _, _ = review_db
    payload = fixture_payload()
    payload['ticker'] = 'SYN_UNITS'
    table = payload['tables']['KQKD']
    for code, value in [('eps_earnings', '750'), ('weighted_average_ordinary_shares', '100')]:
        position = len(table['rows'])
        table['rows'].append({'position': position, 'code': f'NOTE{position}',
                              'label': FACTS[code][4][0], 'note': '', 'cells': [value, '0']})
    table['rows'][1]['cells'] = ['', '']
    rows, tables, summary = parse_statements(payload)
    for table in tables:
        for line in table['lines']:
            if line['code'].startswith('NOTE'):
                line['unit_kind'] = 'per_share'  # Metadata của quy tắc cũ.
    source = {'ticker': payload['ticker'], 'fiscal_year': 2025, 'scope': 'consolidated',
              'sha256': 'd'*64, 'path': 'synthetic-unit-regression.json',
              'context_status': 'verified_ssc_form'}
    run, _ = persist(source, rows, summary, sessions, statements=tables)
    stored_before = read_statements(run, sessions)
    report = ReportReader(sessions, tmp_path).report(run)
    assert basic_eps(report, 'preview')['value'] == '7.5'
    assert basic_eps(report, 'approved')['value'] is None
    assert report['dataset_approved'] is False and report['dataset_reviews'] == []
    assert read_statements(run, sessions) == stored_before
    assert all(line['unit_kind'] == 'per_share' for table in stored_before
               for line in table['lines'] if line['code'].startswith('NOTE'))


def test_eps_chain_has_real_operands_units_review_and_provenance_without_mutation():
    r = complete_report()
    before = deepcopy(r)
    eps = basic_eps(r, 'approved')
    assert eps['value'] == '10' and eps['value_origin'] == 'reported'
    calc = eps['calculation']
    assert calc['value'] == '10' and calc['review_status'] == 'approved'
    assert calc['formula'] == 'eps_earnings / weighted_average_ordinary_shares'
    earnings = calc['inputs']['eps_earnings']
    assert earnings['value'] == '1000' and earnings['value_origin'] == 'calculated'
    parent = earnings['inputs']['net_income_parent']
    assert parent['evidence']['source_sha256'] == r['sha256']
    assert parent['evidence']['row_code'] == '61'
    assert eps['reconciliation']['status'] == 'matched'
    assert r == before


@pytest.mark.parametrize('remove', ['net_income_parent', 'net_income_total'])
def test_missing_profit_can_be_derived_from_other_two_but_no_circular_fill(remove):
    r = complete_report()
    table = r['statements'][-1]
    table['lines'] = [line for line in table['lines'] if line['code'] != FACTS[remove][2]]
    values = financial_inputs(r, 'approved')
    assert values[remove]['value'] == ('1100' if remove == 'net_income_parent' else '1200')
    assert values[remove]['value_origin'] == 'calculated'
    table['lines'] = [line for line in table['lines'] if line['code'] not in {'60', '61'}]
    values = financial_inputs(r, 'approved')
    assert values['net_income_total']['value'] is None and values['net_income_parent']['value'] is None
    assert values['calculated_basic_eps']['value'] is None


def test_explicit_eps_earnings_needs_no_assumed_deductions():
    r = eps_report(value='')
    add_fact(r, 'eps_earnings', '750')
    add_fact(r, 'weighted_average_ordinary_shares', '100')
    eps = basic_eps(r, 'approved')
    assert eps['value'] == '7.5' and eps['value_origin'] == 'calculated'
    assert eps['reported']['value'] is None
    assert 'row_code' not in eps['evidence']
    assert eps['share_basis']['status'] == 'unsupported'


@pytest.mark.parametrize('deductions', [None, '0', '100'])
def test_missing_deductions_never_mean_zero(deductions):
    r = eps_report(value='')
    add_fact(r, 'net_income_parent', '1000')
    add_fact(r, 'weighted_average_ordinary_shares', '100')
    if deductions is not None:
        add_fact(r, 'eps_total_deductions', deductions)
    calc = basic_eps(r, 'approved')['calculation']
    assert calc['value'] == (None if deductions is None else '10' if deductions == '0' else '9')
    if deductions is None:
        assert calc['inputs']['eps_earnings']['calculation']['missing_inputs'] == ['eps_total_deductions']


@pytest.mark.parametrize('value', ['0', '-1'])
def test_nonpositive_average_shares_not_used(value):
    r = complete_report()
    r['statements'][-1]['lines'][-1]['cells'][0] = value
    r['statements'][-1]['lines'][-1]['reviewed_cells'][0] = value
    assert basic_eps(r, 'preview')['calculation']['reason'] == 'nonpositive_denominator'


def test_zero_reported_eps_and_conflicts_are_kept_and_block_payout():
    r = complete_report(reported='0')
    eps = basic_eps(r, 'approved')
    assert eps['value'] == '0' and eps['calculation']['value'] == '10'
    assert eps['reconciliation']['status'] == 'different'
    y = analyze_dividends([r], ledger=ledger(approved=True))['history']['years'][0]
    assert 'conflicting_calculated_eps' in y['payout_percent']['blockers']


def test_calculated_eps_flows_through_payout_without_creating_an_approval_or_share_basis():
    r = complete_report(reported='')
    source = ledger(approved=True)
    before = deepcopy((r, source))
    output = analyze_dividends([r], ledger=source)
    y = output['history']['years'][0]
    assert y['basic_eps']['value'] == '10'
    assert y['basic_eps']['value_origin'] == 'calculated'
    assert y['payout_percent']['value'] == '10000'
    assert y['payout_basis']['method'] == 'reviewed_stable_share_basis'
    assert (r, source) == before
    source['review'] = None
    pending = analyze_dividends([r], mode='preview', ledger=source)['history']['years'][0]
    assert pending['basic_eps']['value'] == '10' and pending['payout_percent']['value'] is None


def test_calculated_loss_is_displayed_but_not_used_as_positive_payout_denominator():
    r = eps_report(value='')
    add_fact(r, 'eps_earnings', '-1000')
    add_fact(r, 'weighted_average_ordinary_shares', '100')
    y = analyze_dividends([r], ledger=ledger(approved=True))['history']['years'][0]
    assert y['basic_eps']['value'] == '-10'
    assert y['payout_percent']['reason'] == 'nonpositive_denominator'


def test_equal_reported_eps_does_not_hide_cross_report_profit_discrepancy():
    old = eps_report(year=2024, value='0')
    new = eps_report(year=2025, value='0', comparative='0')
    for r, total, parent in [(old, '1200', '1100'), (new, '2200', '2100')]:
        add_fact(r, 'net_income_total', total)
        add_fact(r, 'net_income_parent', parent)
        add_fact(r, 'net_income_noncontrolling', '100')
    source = ledger(approved=True)
    source['review'] = None
    output = analyze_dividends([old, new], mode='preview', ledger=source)
    y = output['history']['years'][0]
    assert y['basic_eps']['comparative_check']['status'] == 'matched'
    assert y['basic_eps']['input_version_conflicts'] == ['net_income_total', 'net_income_parent']
    profit = y['basic_eps']['financial_inputs']['net_income_parent']
    assert profit['value'] == '1100'
    assert profit['comparative_check']['comparative']['value'] == '2100'
    assert 'conflicting_eps_inputs_versions' in y['payout_percent']['blockers']
    requirement = next(item for item in output['data_requirements'] if item['function'] == 'F05.5')
    assert any(b['reason'] == 'conflicting_eps_inputs_versions' for b in requirement['blockers'])


def test_monetary_conflict_stops_dependent_eps_even_with_full_approval():
    r = complete_report()
    parent = next(line for line in r['statements'][-1]['lines'] if line['code'] == '61')
    parent['reviewed_cells'][0] = '999'
    eps = basic_eps(r, 'approved')
    assert eps['financial_inputs']['net_income_parent']['value'] == '999'
    assert eps['financial_inputs']['net_income_parent']['reconciliation']['status'] == 'different'
    assert eps['calculation']['value'] is None
    assert eps['financial_inputs']['eps_earnings']['calculation']['reason'] == 'conflicting_calculation_inputs'
    assert eps['value'] == '10'
    y = analyze_dividends([r], ledger=ledger(approved=True))['history']['years'][0]
    assert y['payout_percent']['reason'] == 'conflicting_eps_input_values'


def test_integer_eps_rounding_is_distinguished_from_a_conflict_without_rounding_result():
    r = complete_report(reported='10')
    row = next(line for line in r['statements'][-1]['lines'] if line['code'] == '61')
    # Keep the total relationship consistent, otherwise the numerator is blocked.
    row['reviewed_cells'][0] = '1125'
    next(line for line in r['statements'][-1]['lines'] if line['code'] == '60')['reviewed_cells'][0] = '1225'
    eps = basic_eps(r, 'approved')
    assert eps['calculation']['value'] == '10.25'
    assert eps['reconciliation'] == {'status': 'within_source_precision', 'difference': '0.25'}


@pytest.mark.parametrize('mutation', ['duplicate', 'invalid', 'wrong_period', 'quarter', 'unit', 'rejected', 'scaled_shares', 'diluted'])
def test_invalid_or_ambiguous_inputs_do_not_create_eps(mutation):
    r = complete_report()
    table = r['statements'][-1]
    shares = table['lines'][-1]
    if mutation == 'duplicate':
        table['lines'].append(deepcopy(shares))
    elif mutation == 'invalid':
        shares['reviewed_cells'][0] = 'không rõ'
    elif mutation == 'wrong_period':
        table['columns'][0]['fiscal_year'] = 2024
    elif mutation == 'quarter':
        table['columns'][0]['period_start'] = '2025-10-01'
    elif mutation == 'unit':
        table['metadata']['unit_evidence']['unit'] = 'USD'
    elif mutation == 'rejected':
        r['dataset_review']['decision'] = 'rejected'
    elif mutation == 'scaled_shares':
        shares['label'] += ' (nghìn cổ phiếu)'
    else:
        shares['label'] = 'Số cổ phiếu bình quân dùng để tính lãi suy giảm trên cổ phiếu'
    assert basic_eps(r, 'preview')['calculation']['value'] is None


def test_cash_and_share_units_are_independent_and_current_and_comparative_do_not_mix():
    r = complete_report()
    table = r['statements'][-1]
    table['metadata']['unit_evidence']['unit'] = 'nghìn đồng'
    # Reported EPS requires VND under the existing source convention, but the
    # independent calculation may normalize monetary operands explicitly.
    current = financial_inputs(r, 'approved')
    assert current['calculated_basic_eps']['value'] == '10000'
    assert current['weighted_average_ordinary_shares']['value'] == '100'
    table['lines'][-1]['reviewed_cells'][1] = '200'
    comparative = financial_inputs(r, 'approved', year=2024)
    assert comparative['calculated_basic_eps']['value'] == '5000'
    assert comparative['weighted_average_ordinary_shares']['evidence']['columns'][0]['column_role'] == 'comparative'


def test_review_corrections_require_full_table_approval_and_preview_remains_unreviewed():
    r = complete_report(approved=False, reported='')
    r['statements'][-1]['lines'][-1]['reviewed_cells'][0] = '200'
    assert basic_eps(r, 'approved')['value'] is None
    preview = basic_eps(r, 'preview')
    assert preview['value'] == '10' and preview['status'] == 'preview'
    assert preview['calculation']['inputs']['weighted_average_ordinary_shares']['value'] == '100'


@pytest.mark.parametrize('method', ['direct', 'indirect'])
def test_cfo_missing_is_derived_from_net_investing_financing_without_fx_or_capex_substitution(method):
    r = eps_report()
    r['processing']['cash_flow_method'] = method
    r['statements'][0]['statement_type'] = 'cash_flow_' + method
    r['metrics'][0].update(value=None, approved_value=None, reason='missing_or_ambiguous_row')
    for code, value in [('net_cash_flow', '40'), ('investing_cash_flow', '-60'), ('financing_cash_flow', '-20')]:
        add_fact(r, code, value)
    p = analyze_dividends([r])['points'][0]
    assert p['inputs']['cfo']['value'] == '120'
    assert p['inputs']['cfo']['value_origin'] == 'calculated'
    assert p['inputs']['capex']['value'] == '80'
    assert p['calculations']['cash_after_capex']['value'] == '40'
    assert p['inputs']['cfo']['reported_metric']['value'] is None


def test_known_cfo_conflict_is_not_overwritten_and_blocks_cash_calculations():
    r = eps_report()
    for code, value in [('net_cash_flow', '41'), ('investing_cash_flow', '-60'), ('financing_cash_flow', '-20')]:
        add_fact(r, code, value)
    p = analyze_dividends([r])['points'][0]
    assert p['inputs']['cfo']['value'] == '120'
    assert p['inputs']['cfo']['calculation']['value'] == '121'
    assert p['calculations']['cash_after_capex']['reason'] == 'conflicting_calculation_inputs'


def test_eps_precision_does_not_depend_on_global_decimal_context():
    r = complete_report(reported='')
    r['statements'][-1]['lines'][-1]['reviewed_cells'][0] = '3'
    with localcontext() as context:
        context.prec = 6
        eps = basic_eps(r, 'approved')
    with localcontext() as context:
        context.prec = 64
        assert Decimal(eps['value']) == Decimal(1000) / 3


def test_year_missing_eps_row_can_use_calculation_but_duplicate_eps_row_cannot():
    r = complete_report()
    table = r['statements'][-1]
    table['lines'].append(deepcopy(table['lines'][0]))
    assert basic_eps(r, 'approved')['reason'] == 'ambiguous_basic_eps'
    table['lines'] = [line for line in table['lines'] if line['code'] != '70']
    assert basic_eps(r, 'approved')['value_origin'] == 'calculated'


@pytest.mark.parametrize(('percent', 'par', 'expected'), [('12,5', '10.000', '1250'), ('25', '1.000', '250'), ('0', '10.000', '0')])
def test_cash_dps_can_be_derived_only_from_explicit_percent_of_declared_par(percent, par, expected):
    document = html(text=f'Tỷ lệ thực hiện: {percent}% mệnh giá')
    # Source document fixture only; do not patch any collected financial result.
    if par != '10.000':
        from backend.collection.html import Document
        document = Document(f'''<h3 class="title-category">SYN: Trả cổ tức năm 2025 bằng tiền</h3>
        <div class="time-newstcph">01/06/2026</div><div class="content-category">
        <div class="row"><div class="item-info">Mã chứng khoán:</div><div class="item-info">SYN</div></div>
        <p>Mệnh giá: {par} đồng</p><p>Ngày đăng ký cuối cùng: 20/06/2026</p>
        <p>Tỷ lệ thực hiện: {percent}% mệnh giá</p></div>''').root
    n = parse_notice(document, 'SYN')
    assert n['total_dps_vnd'] == expected
    assert n['components'][0]['dps_vnd'] == expected
    assert n['components'][0]['calculation']['inputs']['par_value_vnd'] == par.replace('.', '')
    assert 'unresolved_profit_year_components' not in n['reasons']
    assert n['payment_status'] != 'paid'


@pytest.mark.parametrize('text', [
    'Tỷ lệ thực hiện: 12%/cổ phiếu (01 cổ phiếu nhận được 01 quyền)',
    'Tỷ lệ thực hiện: 12% mệnh giá<br>Tỷ lệ thực hiện: 15% mệnh giá',
    'Tỷ lệ thực hiện: 12,345% mệnh giá',
    'Tỷ lệ tham dự đại hội: 12% mệnh giá',
    'Tỷ lệ thực hiện: 12% mệnh giá<br>Mệnh giá: 20.000 đồng',
])
def test_cash_dps_does_not_assume_ratio_basis_or_choose_conflicting_par_or_round(text):
    n = parse_notice(html(text=text), 'SYN')
    assert n['total_dps_vnd'] is None
    assert 'unresolved_profit_year_components' in n['reasons']


def test_mixed_notice_does_not_use_stock_or_meeting_percentage():
    purpose = 'Trả cổ tức năm 2025 bằng tiền và cổ tức năm 2025 bằng cổ phiếu'
    n = parse_notice(html(purpose=purpose, text='Tỷ lệ thực hiện: 10% mệnh giá'), 'SYN')
    assert n['total_dps_vnd'] is None
    n = parse_notice(html(purpose=purpose, text='1. Trả cổ tức năm 2025 bằng tiền<br>Tỷ lệ thực hiện: 10% mệnh giá<br>'
                         '2. Phát hành cổ phiếu từ nguồn vốn chủ sở hữu<br>Tỷ lệ thực hiện: 20% mệnh giá'), 'SYN')
    assert n['total_dps_vnd'] == '1000'


def test_percent_dps_keeps_both_reported_and_computed_amounts_when_different():
    n = parse_notice(html(text='Tỷ lệ thực hiện: 12% mệnh giá (1 cổ phiếu nhận 1.000 đồng)'), 'SYN')
    assert n['total_dps_vnd'] == '1000'
    assert n['total_dps_calculation']['value'] == '1200'
    assert n['total_dps_calculation']['reconciliation'] == 'different'
    assert 'cash_ratio_amount_mismatch' in n['reasons']
