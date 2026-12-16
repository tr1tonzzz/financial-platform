"""UC5: ca giả định cho nghiệp vụ; ca PostgreSQL chỉ đọc, không duyệt dữ liệu thật."""
from copy import deepcopy
from decimal import Decimal, localcontext
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.service import ReportReader
from backend.dividends import analyze_dividends
from backend.settings import load_settings
from backend.storage.database import Database


def report(year=2025, run=1, cfo='120', capex='-80', distribution='-60', approved=True, method='indirect'):
    columns = [{'position': 0, 'label': 'Năm nay', 'column_role': 'current', 'basis': 'annual',
                'fiscal_year': year, 'period_kind': 'duration', 'period_start': f'{year}-01-01', 'period_end': f'{year}-12-31'},
               {'position': 1, 'label': 'Năm trước', 'column_role': 'comparative', 'basis': 'annual',
                'fiscal_year': year-1, 'period_kind': 'duration', 'period_start': f'{year-1}-01-01', 'period_end': f'{year-1}-12-31'}]
    lines = [{'position': pos, 'code': code, 'label': label, 'cells': [value, '-999'],
              'reviewed_cells': [value, '-999'], 'unit_kind': 'unspecified'} for pos, (code, label, value) in enumerate([
                  ('21', '1.Tiền chi để mua sắm, xây dựng TSCĐ và các tài sản dài hạn khác', capex),
                  ('36', '6. Cổ tức, lợi nhuận đã trả cho chủ sở hữu', distribution)])]
    return {'run_id': run, 'ticker': 'SYN', 'company_name': 'Synthetic issuer', 'scope': 'consolidated',
            'fiscal_year': year, 'sha256': 'a'*64, 'dataset_approved': approved,
            'dataset_review': {'id': 1} if approved else None,
            'source': {'url': 'https://example.invalid/source', 'context_status': 'verified_ssc_form'},
            'processing': {'cash_flow_method': method},
            'metrics': [{'id': 1, 'metric_code': 'cfo', 'value': cfo, 'approved_value': cfo if approved else None,
                         'review_status': 'approved' if approved else 'pending_review', 'review_revision': 1,
                         'unit': 'VND', 'evidence': {'ticker': 'SYN', 'fiscal_year': year, 'scope': 'consolidated',
                         'period_kind': 'duration', 'period_start': f'{year}-01-01', 'period_end': f'{year}-12-31'}}],
            'statements': [{'key': 'LCTT', 'statement_type': f'cash_flow_{method}', 'columns': columns,
                            'review_status': 'approved' if approved else 'source_unreviewed', 'lines': lines,
                            'metadata': {'applicable': True, 'unit_evidence': {'unit': 'VND', 'method': 'ssc_source_convention'}}}]}


def point(r=None, **kwargs):
    return analyze_dividends([r or report()], **kwargs)['points'][0]


def test_cash_formulas_grouped_definition_and_no_input_mutation():
    r = report()
    before = deepcopy(r)
    output = analyze_dividends([r])
    p = output['points'][0]
    assert p['calculations']['cash_after_capex']['value'] == '40'
    assert p['calculations']['cash_after_distribution']['value'] == '-20'
    with localcontext() as context:
        context.prec = 64
        assert Decimal(p['calculations']['coverage']['value']) == Decimal(120)/140
    assert p['inputs']['distribution']['distribution_kind'] == 'owner_distribution_grouped'
    assert p['inputs']['distribution']['evidence']['columns'][0]['raw_value'] == '-60'
    assert p['interpretation'] == 'CFO của kỳ chưa bao phủ hai khoản chi đã chọn.'
    assert r == before
    assert analyze_dividends([r])['snapshot_id'] == output['snapshot_id']
    assert {item['function'] for item in output['data_requirements']} == {'F05.1', 'F05.2', 'F05.3', 'F05.4', 'F05.5'}
    assert 'payout' not in p['calculations'] and 'dps' not in p['calculations']


def test_distribution_coverage_and_cash_change_use_three_signed_inputs_without_bridging_gaps():
    first = report(year=2023, run=1, cfo='120', capex='-80', distribution='-60')
    second = report(year=2024, run=2, cfo='170', capex='-90', distribution='-40')
    third = report(year=2025, run=3, cfo='150', capex='-90', distribution='0')
    output = analyze_dividends([first, second, third])
    assert output['points'][1]['calculations']['distribution_coverage']['value'] == '2'
    assert output['points'][2]['calculations']['distribution_coverage']['reason'] == 'zero_distribution'
    summary = output['cash_sustainability']
    assert summary['shortfall_years'] == [2023] and summary['lowest_residual_year'] == 2023
    comparison = summary['changes'][0]
    assert comparison['change']['value'] == '60'
    assert {code: cell['value'] for code, cell in comparison['effects'].items()} == {
        'cfo': '50', 'capex': '-10', 'distribution': '20'}
    assert output['selected_year_cash_flow']['periods'][1]['previous']['run_id'] == 1
    gap = analyze_dividends([first, third], requested_years=[2023, 2024, 2025])['cash_sustainability']
    assert gap['evaluated_years'] == [2023, 2025] and gap['changes'] == []


@pytest.mark.parametrize('method', ['direct', 'indirect'])
def test_both_verified_cash_flow_methods(method):
    assert point(report(method=method))['inputs']['capex']['value'] == '80'


@pytest.mark.parametrize(('cfo', 'capex', 'distribution', 'after', 'coverage', 'interpretation'), [
    ('-10', '-80', '-60', '-150', None, 'chưa bao phủ'),
    ('0', '-80', '-60', '-140', '0', 'chưa bao phủ'),
    ('140', '-80', '-60', '0', '1', 'bao phủ hai'),
    ('200', '-80', '-60', '60', None, 'bao phủ hai'),
    ('120', '0', '0', '120', None, 'bao phủ hai'),
    ('120', '-80', '0', '40', '1.5', 'bao phủ hai'),
    ('120', '0', '-60', '60', '2', 'bao phủ hai'),
])
def test_signed_cfo_zero_expenses_and_arithmetic(cfo, capex, distribution, after, coverage, interpretation):
    p = point(report(cfo=cfo, capex=capex, distribution=distribution))
    assert p['calculations']['cash_after_distribution']['value'] == after
    if coverage is not None:
        assert p['calculations']['coverage']['value'] == coverage
    if capex == distribution == '0':
        assert p['calculations']['coverage']['status'] == 'not_applicable'
        assert p['calculations']['coverage']['reason'] == 'zero_selected_outflows'
    assert interpretation in p['interpretation']


@pytest.mark.parametrize(('value', 'reason'), [('', 'missing_or_invalid_current_value'),
    ('—', 'missing_or_invalid_current_value'), ('-', 'missing_or_invalid_current_value'),
    ('NaN', 'missing_or_invalid_current_value'), ('Infinity', 'missing_or_invalid_current_value'),
    ('1e3', 'missing_or_invalid_current_value'), ('-1,00', 'missing_or_invalid_current_value'),
    ('60', 'unexpected_outflow_sign'), ('-0.1', 'invalid_normalized_monetary_value'),
    ('-'+'9'*31, 'invalid_normalized_monetary_value')])
def test_invalid_outflow_preserves_other_calculation(value, reason):
    p = point(report(distribution=value))
    assert p['inputs']['distribution']['reason'] == reason
    assert p['calculations']['cash_after_capex']['value'] == '40'
    assert p['calculations']['cash_after_distribution']['missing_inputs'] == ['distribution']
    assert p['interpretation'] is None


@pytest.mark.parametrize('mode', ['approved', 'preview'])
def test_review_gate_does_not_promote_raw_statement_when_only_six_metrics_are_approved(mode):
    r = report(approved=False)
    r['metrics'][0].update(review_status='approved', approved_value='120')
    p = point(r, mode=mode)
    assert p['inputs']['cfo']['value'] == '120'
    assert p['inputs']['capex']['value'] == ('80' if mode == 'preview' else None)
    if mode == 'approved':
        assert p['inputs']['distribution']['reason'] == 'not_approved'


def test_rejected_cfo_and_revoked_dataset_approval_are_not_reused():
    r = report()
    r['metrics'][0]['review_status'] = 'rejected'
    r['dataset_approved'] = False
    p = point(r, mode='preview')
    assert p['inputs']['cfo']['reason'] == 'rejected'
    assert p['calculations']['coverage']['value'] is None
    assert p['inputs']['capex']['value'] == '80'


def test_current_reviewed_corrections_are_used_without_changing_machine_values():
    r = report()
    row = r['statements'][0]['lines'][1]
    row['reviewed_cells'][0] = '-50'
    output = analyze_dividends([r])
    assert output['points'][0]['calculations']['cash_after_distribution']['value'] == '-10'
    assert row['cells'][0] == '-60'
    r['dataset_review']['id'] += 1
    assert output['snapshot_id'] != analyze_dividends([r])['snapshot_id']
    r['dataset_approved'] = False
    assert point(r, mode='preview')['inputs']['distribution']['value'] == '60'


@pytest.mark.parametrize(('change', 'reason'), [
    ('missing_row', 'missing_or_ambiguous_row'), ('duplicate_row', 'missing_or_ambiguous_row'),
    ('wrong_label', 'unresolved_line_definition'), ('net_investing_label', 'unresolved_line_definition'),
    ('wrong_method', 'unresolved_cash_flow_method'), ('missing_table', 'missing_or_ambiguous_statement'),
    ('duplicate_table', 'missing_or_ambiguous_statement'), ('inactive_table', 'missing_or_ambiguous_statement'),
    ('unit', 'incompatible_unit'), ('unknown_source', 'unsupported_statement_source'),
    ('per_share', 'unresolved_line_definition'),
])
def test_mapping_fails_closed_without_substituting_other_rows(change, reason):
    r = report()
    table = r['statements'][0]
    if change == 'missing_row': table['lines'].pop(0)
    if change == 'duplicate_row': table['lines'].append(deepcopy(table['lines'][0]))
    if change == 'wrong_label': table['lines'][0]['label'] = 'Tiền thu từ thanh lý tài sản'
    if change == 'net_investing_label': table['lines'][0]['label'] = 'Lưu chuyển tiền thuần từ hoạt động đầu tư'
    if change == 'wrong_method': r['processing']['cash_flow_method'] = None
    if change == 'missing_table': r['statements'] = []
    if change == 'duplicate_table': r['statements'].append(deepcopy(table))
    if change == 'inactive_table': table['metadata']['applicable'] = False
    if change == 'unit': table['metadata']['unit_evidence']['unit'] = 'USD'
    if change == 'unknown_source': r['source']['context_status'] = 'unknown'
    if change == 'per_share': table['lines'][0]['unit_kind'] = 'per_share'
    assert point(r)['inputs']['capex']['reason'] == reason


@pytest.mark.parametrize(('key', 'value'), [('period_start', '2025-07-01'), ('period_end', '2025-06-30'),
    ('period_kind', 'instant'), ('basis', 'quarter'), ('fiscal_year', 2024), ('column_role', 'comparative')])
def test_periods_must_be_full_current_year(key, value):
    r = report()
    r['statements'][0]['columns'][0][key] = value
    assert point(r)['inputs']['capex']['reason'] == 'incompatible_period'


@pytest.mark.parametrize(('second', 'reason'), [('-80', None), ('', None), ('-81', 'conflicting_current_columns'),
                                                          ('invalid', 'missing_or_invalid_current_value')])
def test_multiple_current_columns_not_just_first_numeric_cell(second, reason):
    r = report()
    table = r['statements'][0]
    table['columns'].append({**table['columns'][0], 'position': 2})
    for line in table['lines']:
        line['cells'].append(second)
        line['reviewed_cells'].append(second)
    value = point(r)['inputs']['capex']
    assert value['reason'] == reason
    assert value['value'] == ('80' if reason is None else None)


def test_scaled_values_large_decimal_and_parenthesized_outflow():
    r = report(cfo='999999999999999999999999999999', capex='(1,234.5)', distribution='0')
    r['statements'][0]['metadata']['unit_evidence']['unit'] = 'triệu đồng'
    p = point(r)
    assert p['inputs']['capex']['value'] == '1234500000'
    assert p['calculations']['cash_after_distribution']['value'] == '999999999999999999998765499999'


def test_only_explicit_comparative_cells_fill_prior_cash_inputs_and_json_replays():
    import json
    output = analyze_dividends([report()], requested_years=[2024, 2025, 2026])
    assert [p['run_id'] for p in output['points']] == [1, 1, None]
    assert output['points'][0]['inputs']['distribution']['value'] == '999'
    assert output['points'][0]['inputs']['cfo']['value'] is None
    assert output['points'][0]['source_column_role'] == 'comparative'
    assert json.loads(json.dumps(output)) == output
    modified = report()
    modified['sha256'] = 'b'*64
    assert point(modified)['source_sha256'] != output['points'][1]['source_sha256']


@pytest.mark.parametrize('case', ['duplicate_version', 'duplicate_run', 'multiple_company', 'separate', 'empty'])
def test_selection_constraints(case):
    r = report()
    second = report(run=2)
    reports = [r]
    if case == 'duplicate_version': reports.append(second)
    if case == 'duplicate_run': reports.append(r)
    if case == 'multiple_company':
        second['ticker'] = 'OTHER'
        reports.append(second)
    if case == 'separate': r['scope'] = 'separate'
    if case == 'empty': reports = []
    with pytest.raises(ValueError): analyze_dividends(reports)


def test_api_dispatch_and_input_contract():
    class Reader:
        def analyze(self, **kwargs):
            assert kwargs == {'run_ids': [1], 'mode': 'preview', 'kind': 'dividend', 'baseline': None}
            return analyze_dividends([report()], mode=kwargs['mode'])
    with TestClient(create_app(None, Reader())) as client:
        response = client.post('/api/analytics', json={'run_ids': [1], 'kind': 'dividend', 'mode': 'preview'})
        assert response.status_code == 200
        assert response.json()['kind'] == 'dividend'
        for body in [{'run_ids': [], 'kind': 'dividend'}, {'run_ids': [1], 'kind': 'dividend', 'mode': 'bad'}]:
            assert client.post('/api/analytics', json=body).status_code == 422


def test_live_postgres_uc5_snapshot_and_unchanged_reviews():
    settings = load_settings(Path(__file__).resolve().parents[2]/'config/pipeline.json')
    if not settings.database_env.exists(): pytest.skip('Local PostgreSQL not configured')
    with Database.from_env_file(settings.database_env) as database:
        reader = ReportReader(database.sessions, settings.workspace)
        before = reader.reports()
        records = [r for r in before if r['ticker'] in {'VNM', 'HPG'} and r['fiscal_year'] == 2025]
        if not records: pytest.skip('No scoped company data')
        for record in records:
            report_before = reader.report(record['run_id'])
            approved = reader.analyze([record['run_id']], 'approved', 'dividend')
            preview = reader.analyze([record['run_id']], 'preview', 'dividend')
            for value in approved['points'][0]['inputs'].values():
                assert value['value'] is None or value['review_status'] == 'approved'
            inputs = preview['points'][0]['inputs']
            calculations = preview['points'][0]['calculations']
            if all(v['value'] is not None for v in inputs.values()):
                assert Decimal(calculations['cash_after_distribution']['value']) == (
                    Decimal(inputs['cfo']['value']) - Decimal(inputs['capex']['value']) - Decimal(inputs['distribution']['value']))
            assert reader.report(record['run_id']) == report_before
            with TestClient(create_app(None, reader)) as client:
                response = client.post('/api/analytics', json={'run_ids': [record['run_id']], 'mode': 'preview', 'kind': 'dividend'})
                assert response.status_code == 200
                assert response.json()['snapshot_id'] == preview['snapshot_id']
            with pytest.raises(ValueError): reader.analyze([record['run_id']], 'preview', 'dividend', baseline='HPG')
        assert reader.reports() == before


def eps_report(year=2025, value='500', comparative='400', approved=True):
    """Form SSC tổng hợp; số thử không là dữ liệu doanh nghiệp hay tham chiếu chuẩn."""
    r = report(year=year, run=year, approved=approved)
    r['source']['published_at'] = f'28/02/{year+1}'
    r['statements'].append({'key': 'KQKD', 'statement_type': 'income_statement',
        'metadata': {'applicable': True, 'unit_evidence': {'unit': 'VND'}},
        'review_status': 'approved' if approved else 'source_unreviewed',
        'columns': deepcopy(r['statements'][0]['columns']),
        'lines': [{'position': 0, 'code': '70', 'label': '21. Lãi cơ bản trên cổ phiếu(*)',
                   'unit_kind': 'per_share', 'cells': [value, comparative],
                   'reviewed_cells': [value, comparative]}]})
    return r


@pytest.mark.parametrize('mode', ['approved', 'preview'])
def test_ssc_eps_keeps_row_column_source_and_does_not_claim_share_basis(mode):
    from backend.dividends import basic_eps
    r = eps_report()
    original = deepcopy(r)
    eps = basic_eps(r, mode)
    assert eps['value'] == '500' and eps['unit'] == 'VND/share'
    assert eps['evidence']['source_sha256'] == r['sha256']
    assert eps['evidence']['row_code'] == '70'
    assert eps['evidence']['columns'][0]['used_value'] == '500'
    assert eps['run_id'] == r['run_id']
    assert eps['share_basis']['reason'] == 'unsupported_eps_basis_ssc'
    assert r == original


@pytest.mark.parametrize('mode,expected', [('approved', None), ('preview', '500')])
def test_ssc_eps_review_gate_keeps_evidence_even_when_not_approved(mode, expected):
    from backend.dividends import basic_eps
    r = eps_report(approved=False)
    eps = basic_eps(r, mode)
    assert eps['value'] == expected
    assert eps['evidence']['columns'][0]['raw_value'] == '500'
    assert eps['status'] == ('preview' if mode == 'preview' else 'unavailable')
    assert not r['dataset_approved']


def test_ssc_eps_correction_is_used_only_with_effective_full_table_approval():
    from backend.dividends import basic_eps
    r = eps_report()
    r['statements'][-1]['lines'][0]['reviewed_cells'][0] = '600'
    eps = basic_eps(r, 'approved')
    assert eps['value'] == '600'
    assert eps['evidence']['columns'][0]['raw_value'] == '500'
    r['statements'][-1]['review_status'] = 'source_unreviewed'
    assert basic_eps(r, 'approved')['reason'] == 'not_approved'
    assert basic_eps(r, 'preview')['value'] == '500'
    r['dataset_review'] = {'id': 2, 'decision': 'rejected'}
    assert basic_eps(r, 'preview')['reason'] == 'rejected'


@pytest.mark.parametrize('field,bad', [('fiscal_year', 2024), ('basis', 'quarterly'),
    ('period_kind', 'instant'), ('period_start', '2025-07-01'), ('period_end', '2025-06-30')])
def test_ssc_eps_rejects_mislabeled_or_partial_year(field, bad):
    from backend.dividends import basic_eps
    r = eps_report()
    r['statements'][-1]['columns'][0][field] = bad
    assert basic_eps(r, 'preview')['reason'] == 'incompatible_period'


@pytest.mark.parametrize('position', [-1, 9, '0', True])
def test_ssc_eps_invalid_column_positions_do_not_crash_or_select_wrong_cell(position):
    from backend.dividends import basic_eps
    r = eps_report()
    r['statements'][-1]['columns'][0]['position'] = position
    assert basic_eps(r, 'preview')['reason'] == 'missing_or_invalid_current_value'


def test_ssc_eps_conflicting_columns_and_units_are_not_normalized_away():
    from backend.dividends import basic_eps
    r = eps_report()
    t = r['statements'][-1]
    t['columns'].append({**t['columns'][0], 'position': 1})
    assert basic_eps(r, 'preview')['reason'] == 'conflicting_current_columns'
    t['metadata']['unit_evidence']['unit'] = 'million_VND'
    assert basic_eps(r, 'preview')['reason'] == 'eps_unit_not_confirmed'


@pytest.mark.parametrize('comparative,status', [('400', 'matched'), ('410', 'different'), ('', 'unavailable')])
def test_ssc_eps_cross_year_check_keeps_both_values_without_promoting_comparative(comparative, status):
    from backend.dividends.history import analyze_history
    from test_dividend_history import ledger
    old, new = eps_report(year=2024, value='400'), eps_report(comparative=comparative)
    source = ledger(approved=True)
    output = analyze_dividends([new, old], ledger=source)
    eps = output['history']['years'][0]['basic_eps']
    assert eps['value'] == '400'
    assert eps['comparative_check']['status'] == status
    assert eps['comparative_check']['comparative']['value'] == (comparative or None)
    assert eps['comparative_check']['comparative']['run_id'] == 2025
    assert output['history']['years'][1]['payout_percent']['value'] == '200'
    assert output['history']['years'][1]['payout_basis']['method'] == 'reviewed_stable_share_basis'


@pytest.mark.parametrize('mode', ['approved', 'preview'])
def test_reviewed_stable_basis_unlocks_ssc_payout_without_using_legacy_date_or_pdf(mode):
    from test_dividend_history import ledger
    source = ledger(approved=True)
    source['review']['resolution']['eps_basis_dates'] = {'2025': '2026-10-17'}
    r = eps_report()
    # Đường dẫn PDF không tồn tại: phân tích SSC vẫn chạy, không fallback PDF.
    r['source']['attachment'] = {'path': '/does-not-exist.pdf'}
    original = deepcopy((r, source))
    output = analyze_dividends([r], mode=mode, ledger=source)
    y = output['history']['years'][0]
    assert y['basic_eps']['value'] == '500'
    assert y['annual_dps']['value'] == '1000'
    assert y['payout_percent']['value'] == '200'
    assert y['payout_basis']['method'] == 'reviewed_stable_share_basis'
    assert y['payout_percent']['status'] == ('preview' if mode == 'preview' else 'available')
    assert (r, source) == original
    source['review']['resolution']['basis_complete'] = False
    assert analyze_dividends([r], mode=mode, ledger=source)['history']['years'][0]['payout_percent']['value'] is None


def test_dividend_cash_analysis_does_not_use_pdf_metrics_as_ssc_inputs():
    r = report()
    r['source']['context_status'] = 'verified_pdf'
    inputs = point(r, mode='preview')['inputs']
    assert all(v['value'] is None and v['reason'] == 'unsupported_statement_source' for v in inputs.values())


@pytest.mark.parametrize('method', ['direct', 'indirect'])
@pytest.mark.parametrize('mode,approved,expected', [
    ('preview', False, '120'), ('approved', False, None), ('approved', True, '120'),
])
def test_verified_pdf_cash_analysis_preserves_review_gates(method, mode, approved, expected):
    r = report(approved=approved, method=method)
    r['source']['context_status'] = 'verified_pdf_statements'
    r['pipeline'] = 'pdf_financial_statements_v1'
    r['processing'].update(all_pages_processed=True, extraction_method='paddle_detection_vietocr')
    before = deepcopy(r)
    p = point(r, mode=mode)
    assert p['inputs']['cfo']['value'] == expected
    assert p['calculations']['cash_after_distribution']['value'] == ('-20' if expected else None)
    if expected is None:
        assert p['inputs']['cfo']['reason'] == 'not_approved'
    assert r == before


@pytest.mark.parametrize('defect', ['partial_pages', 'legacy_pipeline', 'wrong_ocr', 'rejected'])
def test_pdf_cash_analysis_does_not_admit_incomplete_or_rejected_sources(defect):
    r = report()
    r['source']['context_status'] = 'verified_pdf_statements'
    r['pipeline'] = 'pdf_financial_statements_v1'
    r['processing'].update(all_pages_processed=True, extraction_method='paddle_detection_vietocr')
    if defect == 'partial_pages': r['processing']['all_pages_processed'] = False
    if defect == 'legacy_pipeline': r['pipeline'] = 'manual_pdf'
    if defect == 'wrong_ocr': r['processing']['extraction_method'] = 'unknown'
    if defect == 'rejected': r['metrics'][0]['review_status'] = 'rejected'
    p = point(r, mode='preview')
    assert p['inputs']['cfo']['value'] is None
    assert p['inputs']['cfo']['reason'] == ('rejected' if defect == 'rejected' else 'unsupported_statement_source')
    assert p['calculations']['cash_after_distribution']['value'] is None


@pytest.mark.parametrize('mode', ['preview', 'approved'])
@pytest.mark.parametrize('defect,reason', [
    (None, None), ('unconfirmed', 'share_basis_not_confirmed'),
    ('unknown_publication', 'missing_eps_publication_date'),
    ('future_publication', 'eps_source_after_cutoff'),
    ('pending_eps', 'not_approved'), ('rejected_eps', 'rejected'),
    ('stock_event', 'eps_basis_requires_event_reconciliation'),
])
def test_verified_pdf_eps_uses_same_payout_evidence_contract_as_ssc(mode, defect, reason):
    from test_dividend_history import ledger
    source, r = ledger(approved=True), eps_report()
    r['source']['context_status'] = 'verified_pdf_statements'
    r['pipeline'] = 'pdf_financial_statements_v1'
    r['processing'].update(all_pages_processed=True, extraction_method='paddle_detection_vietocr')
    if defect == 'unconfirmed': source['review']['resolution']['basis_complete'] = False
    if defect == 'unknown_publication': r['source'].pop('published_at')
    if defect == 'future_publication': r['source']['published_at'] = '01/01/2027'
    if defect == 'pending_eps':
        r['dataset_approved'] = False
        r['dataset_review'] = None
        r['statements'][-1]['review_status'] = 'source_unreviewed'
    if defect == 'rejected_eps': r['dataset_review'] = {'id': 2, 'decision': 'rejected'}
    if defect == 'stock_event':
        source['payload']['notices'].append({'notice_id': 'extra', 'published_date': '2025-03-01',
            'kind': 'share_registration', 'parse_status': 'needs_resolution', 'reasons': []})
    before = deepcopy((source, r))
    y = analyze_dividends([r], mode=mode, ledger=source)['history']['years'][0]
    if reason is None or (defect == 'pending_eps' and mode == 'preview'):
        assert y['payout_percent']['value'] == '200'
        assert y['payout_basis']['method'] == 'reviewed_stable_share_basis'
    else:
        assert y['payout_percent']['value'] is None
        assert reason in y['payout_percent']['blockers']
    assert (source, r) == before


@pytest.mark.parametrize('mode', ['approved', 'preview'])
@pytest.mark.parametrize('change,reason', [
    ('unconfirmed', 'share_basis_not_confirmed'),
    ('partial_catalog', 'incomplete_share_basis_coverage'),
    ('partial_pages', 'incomplete_share_basis_coverage'),
    ('scope_year', 'incomplete_share_basis_coverage'),
    ('no_record_date', 'missing_record_date'),
    ('record_after_cutoff', 'incomplete_share_basis_coverage'),
    ('unknown_publication', 'missing_eps_publication_date'),
    ('later_publication', 'eps_source_after_cutoff'),
    ('stock_registration', 'eps_basis_requires_event_reconciliation'),
    ('unsupported_stock_event', 'unresolved_share_basis_event'),
])
def test_stable_basis_payout_checks_full_scope_dates_and_all_share_notices(mode, change, reason):
    from test_dividend_history import ledger
    source, r = ledger(approved=True), eps_report()
    if change == 'unconfirmed': source['review']['resolution']['basis_complete'] = False
    if change == 'partial_catalog': source['payload']['catalog_complete'] = False
    if change == 'partial_pages': source['payload']['pages_visited'] = 0
    if change == 'scope_year': source['payload']['end_year'] = 2024
    if change == 'no_record_date': source['payload']['notices'][0]['record_date'] = None
    if change == 'record_after_cutoff': source['payload']['notices'][0]['record_date'] = '2027-01-01'
    if change == 'unknown_publication': r['source'].pop('published_at')
    if change == 'later_publication': r['source']['published_at'] = '01/01/2027'
    if change in {'stock_registration', 'unsupported_stock_event'}:
        source['payload']['notices'].append({'notice_id': '2', 'published_date': '2026-03-01',
            'kind': 'share_registration' if change == 'stock_registration' else 'unsupported_corporate_action',
            'parse_status': 'needs_resolution', 'reasons': []})
    original = deepcopy((source, r))
    y = analyze_dividends([r], mode=mode, ledger=source)['history']['years'][0]
    assert y['payout_percent']['value'] is None
    assert reason in y['payout_percent']['blockers']
    assert y['payout_percent']['reason'] in y['payout_percent']['blockers']
    assert (source, r) == original


def test_payout_mismatch_check_does_not_silently_use_later_eps():
    from test_dividend_history import ledger, notice
    source = ledger([notice(year=2024, record='2025-06-20')], approved=True)
    old, new = eps_report(year=2024, value='400'), eps_report(comparative='410')
    y = analyze_dividends([old, new], ledger=source)['history']['years'][0]
    assert y['basic_eps']['value'] == '400'
    assert y['basic_eps']['comparative_check']['comparative']['value'] == '410'
    assert y['payout_percent']['reason'] == 'conflicting_eps_versions'
    assert y['payout_percent']['value'] is None


def test_no_share_events_without_review_is_not_evidence_even_in_preview():
    from test_dividend_history import ledger
    y = analyze_dividends([eps_report(approved=False)], mode='preview', ledger=ledger())['history']['years'][0]
    assert y['basic_eps']['value'] == '500'
    assert y['payout_percent']['value'] is None
    assert y['payout_basis']['reason'] == 'share_basis_not_confirmed'


def test_preview_can_use_unapproved_eps_with_reviewed_stable_basis_without_approving_it():
    from test_dividend_history import ledger
    r, source = eps_report(approved=False), ledger(approved=True)
    assert analyze_dividends([r], mode='approved', ledger=source)['history']['years'][0]['payout_percent']['reason'] == 'not_approved'
    y = analyze_dividends([r], mode='preview', ledger=source)['history']['years'][0]
    assert y['payout_percent']['value'] == '200'
    assert y['payout_percent']['status'] == 'preview'
    assert y['payout_basis']['review_revision'] == source['review_revision']
    assert y['payout_basis']['eps_source_sha256'] == r['sha256']
    assert not r['dataset_approved']
