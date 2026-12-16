"""Kiểm chống gán số quý vào năm trên form SSC bằng dữ liệu tổng hợp."""
from copy import deepcopy

import pytest
from sqlalchemy import select

from backend.analytics import facts
from backend.api.service import ReportReader
from backend.dividends import analyze_dividends, basic_eps
from backend.extraction.statements import parse_statements, validate_statement_periods
from backend.storage.models import CandidateReview
from backend.storage.repository import persist
from backend.storage.reviews import approve_report
from test_ssc_statements import fixture_payload
from test_dividends import eps_report
from test_dividend_history import ledger
from test_reviews import review_db


def add_row(table, code, label, cells):
    table['rows'].append({'position': len(table['rows']), 'code': code, 'label': label, 'note': '', 'cells': cells})


def mixed_period_payload(*, cumulative=False):
    payload = fixture_payload()
    add_row(payload['tables']['KQKD'], '50', 'Tổng lợi nhuận kế toán trước thuế', ['300', '200'])
    add_row(payload['tables']['LCTT-GT'], '01', 'Lợi nhuận trước thuế', ['1300', '900'])
    if cumulative:
        table = payload['tables']['KQKD']
        table['headers'] += ['Lũy kế từ đầu năm đến cuối kỳ này Năm nay', 'Lũy kế từ đầu năm đến cuối kỳ này Năm trước']
        for row in table['rows']:
            row['cells'] += ['1100', '700'] if row['code'] == '60' else ['10', '6'] if row['code'] == '70' else ['1300', '900']
    return payload


def checked_report(year, pbt, comparative_pbt, annual, comparative_annual, *, approved=True):
    r = eps_report(year=year, value='0', comparative='0', approved=approved)
    for table, code, label, cells in [
        (r['statements'][-1], '50', 'Tổng lợi nhuận kế toán trước thuế', [pbt, comparative_pbt]),
        (r['statements'][0], '01', 'Lợi nhuận trước thuế', [annual, comparative_annual]),
    ]:
        table['lines'].append({'position': len(table['lines']), 'code': code, 'label': label,
                               'unit_kind': 'unspecified', 'cells': cells, 'reviewed_cells': cells})
    r['statements'], checks = validate_statement_periods(r['statements'], 'indirect', reviewed=approved)
    r['processing']['period_checks'] = checks
    return r


def test_wrong_period_is_blocked_even_when_annual_form_metadata_matches():
    payload = mixed_period_payload()
    before = deepcopy(payload)
    rows, tables, summary = parse_statements(payload)
    income = next(s for s in tables if s['key'] == 'KQKD')
    ni = next(r for r in rows if r['metric_code'] == 'net_income_total')
    assert ni['value_vnd'] is None and ni['reason'] == 'inconsistent_statement_period'
    assert {c['status'] for c in summary['period_checks']} == {'different'}
    assert income['lines'][0]['cells'] == payload['tables']['KQKD']['rows'][0]['cells']
    assert payload == before


def test_a_valid_cumulative_column_is_used_without_adding_quarter_and_year():
    rows, tables, summary = parse_statements(mixed_period_payload(cumulative=True))
    ni = next(r for r in rows if r['metric_code'] == 'net_income_total')
    assert ni['value_vnd'] == '1100'
    assert [c['position'] for c in ni['evidence']['columns']] == [2]
    assert [c['status'] for c in summary['period_checks']] == ['different', 'different', 'matched', 'matched']


@pytest.mark.parametrize('problem', ['direct', 'missing_anchor', 'ambiguous_anchor', 'unrecognized_unit'])
def test_a_check_without_comparable_inputs_does_not_invent_a_period(problem):
    payload = mixed_period_payload()
    if problem == 'direct':
        payload['context']['cash_flow_method'] = 'direct'
    elif problem == 'missing_anchor':
        payload['tables']['LCTT-GT']['rows'].pop()
    elif problem == 'ambiguous_anchor':
        table = payload['tables']['LCTT-GT']
        add_row(table, '01', 'Lợi nhuận trước thuế', ['1400', '900'])
    rows, tables, summary = parse_statements(payload)
    if problem == 'unrecognized_unit':
        tables[-1]['metadata']['unit_evidence'] = {'unit': 'USD'}
        _, checks = validate_statement_periods(tables, 'indirect')
        assert checks == []
    else:
        assert summary['period_checks'] == []


def test_eps_from_wrong_period_is_not_displayed_as_annual_zero():
    r = checked_report(2024, '300', '200', '1300', '900')
    eps = basic_eps(r, 'approved')
    assert eps['value'] is None and eps['reason'] == 'inconsistent_statement_period'
    assert eps['evidence']['excluded_columns'][0]['position'] == 0


@pytest.mark.parametrize('approved', [False, True])
def test_comparative_fallback_requires_annual_crosscheck_and_keeps_source_review(approved):
    old = checked_report(2024, '300', '200', '1300', '900')
    new = checked_report(2025, '1700', '1300', '1700', '1300', approved=approved)
    source = ledger(approved=True)
    before = deepcopy((old, new, source))
    y = analyze_dividends([old, new], ledger=source)['history']['years'][0]
    eps = y['basic_eps']
    assert eps['value'] == ('0' if approved else None)
    assert eps['source_fiscal_year'] == 2025 and eps['source_column_role'] == 'comparative'
    assert eps['excluded_original']['reason'] == 'inconsistent_statement_period'
    assert 'original_income_period_mismatch' in eps['warnings']
    assert (old, new, source) == before
    if not approved:
        assert eps['reason'] == 'not_approved'


def test_another_unchecked_source_does_not_repair_invalid_annual_data():
    old = checked_report(2024, '300', '200', '1300', '900')
    new = eps_report(year=2025, value='999', comparative='888')
    eps = analyze_dividends([old, new], mode='preview', ledger=ledger())['history']['years'][0]['basic_eps']
    assert eps['value'] is None and eps['run_id'] == old['run_id']


def test_legacy_approved_metric_cannot_bypass_new_period_quality_gate():
    r = checked_report(2024, '300', '200', '1300', '900')
    r['metrics'].append({'metric_code': 'net_income_total', 'value': '250', 'approved_value': '250',
                         'review_status': 'approved', 'unit': 'VND',
                         'evidence': {'ticker': 'SYN', 'fiscal_year': 2024, 'scope': 'consolidated',
                                      'period_kind': 'duration', 'period_start': '2024-01-01', 'period_end': '2024-12-31',
                                      'evidence': {'statement_key': 'KQKD', 'columns': [{'position': 0}]}}})
    value = facts(r, 'approved')['net_income_total']
    assert value['value'] is None and value['reason'] == 'inconsistent_statement_period'


def test_bulk_review_rejects_mixed_periods_atomically(review_db, tmp_path):
    sessions, _, _ = review_db
    payload = mixed_period_payload()
    # Persist a legacy result to verify the new guard also covers existing data.
    payload['tables']['LCTT-GT']['rows'][-1]['cells'] = ['300', '200']
    rows, tables, summary = parse_statements(payload)
    tables[-1]['lines'][-1]['cells'] = ['1300', '900']
    source = {'ticker': payload['ticker'], 'fiscal_year': payload['fiscal_year'], 'scope': 'consolidated',
              'sha256': 'e'*64, 'path': 'synthetic-ssc.json', 'context_status': 'verified_ssc_form'}
    identifier, _ = persist(source, rows, summary, sessions, statements=tables)
    reader = ReportReader(sessions, tmp_path)
    report = reader.report(identifier)
    assert any(c['status'] == 'different' for c in report['processing']['period_checks'])
    import csv
    from io import StringIO
    from backend.api.service import export_csv
    exported = next(r for r in csv.DictReader(StringIO(export_csv(report).lstrip('\ufeff')))
                    if r['metric_code'] == 'net_income_total')
    assert exported['value'] == '' and exported['reason'] == 'inconsistent_statement_period'
    assert exported['extracted_value'] == '100'
    revisions = {str(m['id']): m['review_revision'] for m in report['metrics']}
    with pytest.raises(ValueError, match='không khớp LCTT'):
        approve_report(sessions, identifier, 'Synthetic tester', 'Synthetic period check', revisions)
    with sessions() as db:
        assert db.scalars(select(CandidateReview)).all() == []
