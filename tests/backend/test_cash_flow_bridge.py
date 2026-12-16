"""Số giả định kiểm cầu nối; không là kết quả hoặc bộ số chuẩn doanh nghiệp."""
from copy import deepcopy
from decimal import Decimal

import pytest

from backend.analytics import analyze_reports
from backend.cash_flow_bridge import LINES, OPERANDS, analyze_cash_flow
from backend.extraction.statements import parse_statements
from test_ssc_statements import fixture_payload
from test_analytics import report as core_report


def report(*, approved=True, method='indirect', unit='VND'):
    payload = fixture_payload(unit=unit, method=method)
    values = {code: (1000 if code == '01' else -20 if code in {'09', '10', '14', '15', '17'} else 10)
              for code in OPERANDS}
    values['08'] = sum(values[c] for c in OPERANDS if int(c) <= 7)
    values['20'] = sum(values[c] for c in OPERANDS)
    payload['tables']['LCTT-GT']['rows'] = [
        {'position': i, 'code': code, 'label': ('- ' if role == 'leaf' else '') + aliases[0],
         'note': '', 'cells': [str(values[code]), str(values[code] // 2)]}
        for i, (code, (_, role, _, aliases)) in enumerate(LINES.items())]
    # Tổng cột so sánh được tính từ từng ô, không lấy nửa tổng khi có số lẻ.
    rows = payload['tables']['LCTT-GT']['rows']
    for code, operands in [('08', [c for c in OPERANDS if int(c) <= 7]), ('20', OPERANDS)]:
        next(r for r in rows if r['code'] == code)['cells'][1] = str(sum(int(r['cells'][1]) for r in rows if r['code'] in operands))
    _, tables, processing = parse_statements(payload)
    for table in tables:
        table['review_status'] = 'approved' if approved else 'pending_review'
        for row in table['lines']:
            row['reviewed_cells'] = list(row['cells']) if approved else None
    r = core_report()
    r.update(source={'context_status': 'verified_ssc_form'}, dataset_approved=approved,
             dataset_review={'id': 8, 'decision': 'approved'} if approved else None,
             statements=tables, processing=processing)
    return r


def row(r, code):
    return next(line for table in r['statements'] if table['statement_type'] == 'cash_flow_indirect'
                for line in table['lines'] if line['code'] == code)


def current(r, mode='approved'):
    return analyze_cash_flow([r], mode, [2025])['periods'][0]['current']


def test_bridge_preserves_signed_leaves_and_excludes_subtotal_from_the_sum():
    r = report(); before = deepcopy(r)
    result = current(r)
    assert result['status'] == 'available' and result['complete'] and result['reconciled']
    assert result['calculated_cfo']['value'] == result['lines']['20']['value']
    assert result['reconciliation']['residual']['value'] == '0'
    assert result['lines']['09']['value'] == '-20'
    assert result['lines']['08']['role'] == 'subtotal'
    assert '08' not in result['calculated_cfo']['operands']
    assert result['lines']['02']['parent'] == '08'
    assert len(result['steps']) == 5 and result['steps'][-1]['after'] == result['lines']['20']['value']
    assert result['lines']['09']['evidence']['columns'][0]['raw_value'] == '-20'
    assert r == before


@pytest.mark.parametrize('mode', ['approved', 'preview'])
def test_review_gate_uses_full_table_approval_even_if_six_core_metrics_are_approved(mode):
    r = report(approved=False)
    assert all(m['review_status'] == 'approved' for m in r['metrics'])
    result = current(r, mode)
    assert result['status'] == ('partial' if mode == 'approved' else 'preview')
    assert (result['lines']['01']['value'] is None) == (mode == 'approved')
    assert r['dataset_approved'] is False


@pytest.mark.parametrize('defect,reason', [
    ('blank', 'empty_financial_cell'), ('missing', 'missing_financial_row'),
    ('duplicate', 'ambiguous_financial_row'), ('label', 'unresolved_line_definition'),
    ('quarter', 'incompatible_period'), ('unit', 'incompatible_unit'), ('rejected', 'rejected'),
    ('unknown_zero_line', 'unmapped_operating_line'),
])
def test_missing_and_unmapped_inputs_do_not_become_zero_or_complete(defect, reason):
    r = report(); table = next(t for t in r['statements'] if t['statement_type'] == 'cash_flow_indirect')
    if defect == 'blank': row(r, '09')['reviewed_cells'][0] = ''
    elif defect == 'missing': table['lines'].remove(row(r, '09'))
    elif defect == 'duplicate': table['lines'].append(deepcopy(row(r, '09')))
    elif defect == 'label': row(r, '09')['label'] = 'Tiền thu từ bán hàng'
    elif defect == 'quarter': table['columns'][0]['period_start'] = '2025-10-01'
    elif defect == 'unit': table['metadata']['unit_evidence']['unit'] = 'USD'
    elif defect == 'rejected': table['review_status'] = 'rejected'
    elif defect == 'unknown_zero_line': table['lines'].insert(1, {**deepcopy(row(r, '09')), 'code': '09.1', 'cells': ['0', '0'], 'reviewed_cells': ['0', '0']})
    result = current(r)
    assert result['status'] == 'partial' and not result['complete'] and not result['steps']
    assert reason in {v['reason'] for v in result['issues']}
    if defect == 'unknown_zero_line': assert result['reconciliation']['status'] == 'matched'


@pytest.mark.parametrize('code', ['08', '20'])
def test_subtotal_and_total_conflicts_are_visible_and_not_absorbed_into_other_lines(code):
    r = report(); row(r, code)['reviewed_cells'][0] = '99999'
    result = current(r)
    assert result['status'] == 'mismatch' and result['complete'] and not result['reconciled']
    assert not result['steps']
    check = result['subtotal_check' if code == '08' else 'reconciliation']
    assert check['status'] == 'different' and check['residual']['value'] != '0'
    assert result['lines']['09']['value'] == '-20'


@pytest.mark.parametrize('method,reason', [('direct', 'direct_cash_flow_method'), (None, 'unresolved_cash_flow_method')])
def test_direct_and_unknown_methods_never_generate_an_indirect_bridge(method, reason):
    r = report(method=method)
    result = current(r, 'preview')
    assert result['status'] == 'unavailable' and result['reason'] == reason
    assert not result['steps'] and result['calculated_cfo']['value'] is None


def test_zero_cfo_and_negative_profit_keep_their_sign_without_growth_or_screening():
    r = report()
    for code in LINES: row(r, code)['reviewed_cells'] = ['0', '0']
    row(r, '01')['reviewed_cells'][0] = '-50'
    row(r, '02')['reviewed_cells'][0] = '50'
    result = current(r)
    assert result['reconciled'] and result['lines']['20']['value'] == '0'
    assert result['steps'][0]['after'] == '-50'


def test_same_version_comparative_column_is_explicit_and_deltas_conserve_the_total():
    r = report()
    result = analyze_cash_flow([r], 'approved', [2024, 2025])
    assert result['periods'][0]['current']['reason'] == 'missing_report'
    p = result['periods'][1]
    assert p['previous']['source_column_role'] == 'comparative' and p['previous']['year'] == 2024
    assert p['previous']['run_id'] == r['run_id']
    assert p['previous']['lines']['09']['evidence']['columns'][0]['fiscal_year'] == 2024
    assert p['change']['complete'] and p['change']['reconciliation']['residual']['value'] == '0'
    assert sum(Decimal(c['value']) for c in p['change']['contributions'].values()) == Decimal(p['change']['difference']['value'])


def test_rounding_bound_follows_source_scale_and_corrections_remain_traceable():
    r = report(unit='triệu đồng')
    row(r, '20')['reviewed_cells'][0] = str(int(row(r, '20')['cells'][0]) + 1)
    result = current(r)
    assert result['reconciliation']['status'] == 'within_rounding_bound'
    assert result['reconciliation']['residual']['value'] == '1000000'
    assert result['reconciliation']['tolerance_vnd'] == '8500000'
    proof = result['lines']['20']['evidence']['columns'][0]
    assert proof['raw_value'] != proof['used_value']


def test_analysis_export_and_hash_include_bridge_sources_and_deltas():
    r = report()
    output = analyze_reports([r])
    assert output['cash_flow_analysis']['formula_version'] == 'ssc-indirect-cfo-v1'
    before = output['snapshot_id']
    row(r, '09')['reviewed_cells'][1] = '99'
    assert analyze_reports([r])['snapshot_id'] != before
    assert 'cash_flow_analysis' not in analyze_reports([r, {**deepcopy(r), 'ticker': 'OTHER', 'run_id': 2}], kind='comparison', baseline=r['ticker'])
