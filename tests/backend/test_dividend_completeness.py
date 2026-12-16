"""Kiểm thử hợp đồng UC5: lịch sử độc lập, sửa lịch trả và chuỗi cổ phiếu.

Dữ liệu tổng hợp chỉ nằm trong test/schema tạm; không duyệt doanh nghiệp thật.
"""
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.service import ReportReader
from backend.dividends import analyze_dividends, dividend_requirements
from backend.dividends.history import analyze_history
from backend.dividends.review import amendment_details
from backend.extraction.dividends import parse_notice
from backend.storage.dividends import store_collection, review_collection, validate_resolution
from test_dividend_history import ledger, notice, html, source_payload, pg
from test_dividends import report


def test_dividend_only_history_keeps_all_years_and_marks_financial_inputs_missing():
    source = ledger([notice(year=2024, dps='800', record='2025-06-20'), notice('2')], approved=True)
    original = deepcopy(source)
    output = analyze_dividends([], ledger=source)
    assert output['years'] == [2024, 2025]
    assert [y['annual_dps']['value'] for y in output['history']['years']] == ['800', '1000']
    assert output['history']['years'][1]['changes']['growth']['value'] == '25.00'
    assert all(p['run_id'] is None for p in output['points'])
    assert all(p['inputs']['cfo']['reason'] == 'missing_report' for p in output['points'])
    assert all(y['basic_eps']['reason'] == 'missing_basic_eps' for y in output['history']['years'])
    assert source == original


def test_missing_financial_year_does_not_drop_dividends_or_break_source_selection():
    source = ledger([notice(year=2024, dps='800', record='2025-06-20'), notice('2')], approved=True)
    output = analyze_dividends([report()], ledger=source, requested_years=[2024, 2025])
    assert output['points'][0]['run_id'] == 1
    assert output['points'][0]['source_fiscal_year'] == 2025
    assert output['points'][0]['source_column_role'] == 'comparative'
    assert output['points'][0]['inputs']['cfo']['value'] is None  # Fixture has no comparative CFO row.
    assert output['history']['years'][0]['reference_dps']['value'] == '800'
    assert output['history']['years'][1]['changes']['delta']['value'] == '200'
    assert output['history']['trend_summary']['comparable_years'] == 2
    assert output['history']['trend_summary']['longest_positive_streak_in_selection'] == 2


def test_history_cannot_be_joined_to_another_company_or_empty_sources():
    source = ledger()
    financial = report()
    financial['ticker'] = 'OTHER'
    with pytest.raises(ValueError, match='cùng doanh nghiệp'):
        analyze_dividends([financial], ledger=source)
    with pytest.raises(ValueError):
        analyze_dividends([])
    with pytest.raises(ValueError):
        analyze_dividends([], ledger=source, requested_years=list(range(2000, 2030)))


def test_missing_year_is_not_zero_or_part_of_a_positive_streak():
    source = ledger([notice(year=2023, record='2024-06-20'), notice('2')], approved=True)
    source['payload']['start_year'] = 2023
    source['review']['resolution']['complete_years'] = [2023, 2024, 2025]
    history = analyze_history(source, [2023, 2024, 2025], 'approved')
    summary = history['trend_summary']
    assert summary['longest_positive_streak_in_selection'] == 1
    assert summary['transitions'] == []
    assert summary['missing_years'] == [{'year': 2024, 'reason': 'no_cash_notice_not_zero'}]
    assert history['years'][1]['reference_dps']['value'] is None


def test_trend_counts_increase_decrease_and_flat_without_a_rating():
    source = ledger([notice('1', 2022, '100', '2023-06-20'), notice('2', 2023, '200', '2024-06-20'),
                     notice('3', 2024, '150', '2025-06-20'), notice('4', 2025, '150', '2026-06-20')], approved=True)
    source['payload']['start_year'] = 2022
    source['review']['resolution']['complete_years'] = [2022, 2023, 2024, 2025]
    history = analyze_history(source, [2022, 2023, 2024, 2025], 'approved')
    assert [t['direction'] for t in history['trend_summary']['transitions']] == ['increase', 'decrease', 'unchanged']
    assert history['trend_summary']['longest_positive_streak_in_selection'] == 4
    assert 'rating' not in history['trend_summary']


def test_missing_payment_schedule_does_not_hide_known_amount_or_annual_dps():
    n = notice()
    n['reasons'] = ['missing_payment_schedule']
    source = ledger([n], approved=True)
    history = analyze_history(source, [2025], 'approved')
    row = history['years'][0]
    assert row['known_dps']['value'] == row['annual_dps']['value'] == '1000'
    requirements = dividend_requirements(history, [2025])
    assert {'year': None, 'reason': 'missing_payment_schedule'} in requirements[1]['blockers']


@pytest.mark.parametrize('mode', ['approved', 'preview'])
def test_orphan_registration_never_substitutes_for_a_verified_factor(mode):
    registration = {'notice_id': '2', 'kind': 'share_registration', 'published_date': '2026-06-01',
                    'reasons': [], 'parse_status': 'needs_resolution'}
    row = analyze_history(ledger([notice(), registration], approved=True), [2025], mode, reference='2026-10-17')['years'][0]
    assert row['reference_dps']['reason'] == 'unresolved_share_basis_event'
    assert row['basis_chain'] == []


def test_same_effective_date_does_not_multiply_independent_share_ratios():
    stocks = [{'notice_id': i, 'kind': 'free_share_issue', 'published_date': '2026-06-01',
               'record_date': '2026-07-02', 'reasons': [], 'parse_status': 'parsed',
               'share_ratio': {'factor': factor}} for i, factor in [('2', '1.1'), ('3', '1.2')]]
    source = ledger([notice(), *stocks], approved=True)
    source['review']['resolution']['basis_events'] = {
        i: {'effective_date': '2026-07-01', 'evidence_notice_id': i, 'date_kind': 'ex_date'} for i in ['2', '3']}
    row = analyze_history(source, [2025], 'approved', reference='2026-10-17')['years'][0]
    assert row['reference_dps']['reason'] == 'ambiguous_share_event_chain'
    assert row['basis_chain'] == []


def schedule_amendment(identifier='2', published='2026-06-05', before='15/07/2026', after='30/07/2026'):
    return {'notice_id': identifier, 'ticker': 'SYN', 'kind': 'amendment', 'published_date': published,
        'parse_status': 'needs_resolution', 'reference_dates': ['2026-06-01'], 'reasons': ['unresolved_amendment'],
        'components': [], 'source_text': f'''Thông tin đã thông báo tại Thông báo số 123/TB-VSDC ngày 01/06/2026:
- Ngày thanh toán: {before}.
- Thông tin điều chỉnh:
- Ngày thanh toán: {after}.
Các nội dung khác tại Thông báo số 123/TB-VSDC không thay đổi.'''}


def payment_ledger(*amendments):
    original = notice()
    original['scheduled_payment_date'] = '2026-07-15'
    return ledger([original, *amendments])


def test_payment_only_amendment_updates_timeline_without_rewriting_cash_or_source():
    source = payment_ledger(schedule_amendment())
    original = deepcopy(source)
    output = analyze_history(source, [2025], 'preview')
    cash = next(n for n in output['timeline'] if n['notice_id'] == '1')
    assert cash['original_scheduled_payment_date'] == '2026-07-15'
    assert cash['scheduled_payment_date'] == '2026-07-30'
    assert cash['payment_schedule_amendments'] == ['2']
    assert output['years'][0]['known_dps']['value'] == '1000'
    assert output['years'][0]['annual_dps']['value'] is None
    assert source == original and source['review'] is None


def test_multiple_schedule_changes_require_an_unbroken_chain_and_unique_order():
    first = schedule_amendment()
    second = schedule_amendment('3', '2026-06-10', '30/07/2026', '15/08/2026')
    source = payment_ledger(second, first)  # Source array order is not event order.
    output = analyze_history(source, [2025], 'preview')
    assert next(n for n in output['timeline'] if n['notice_id'] == '1')['scheduled_payment_date'] == '2026-08-15'
    assert output['years'][0]['known_dps']['value'] == '1000'
    second['published_date'] = first['published_date']
    output = analyze_history(source, [2025], 'preview')
    assert output['automatic_payment_amendments'] == {}
    assert output['years'][0]['known_dps']['reason'] == 'unresolved_amendment'


def test_changed_amount_or_broken_previous_schedule_is_not_automatically_resolved():
    amendment = schedule_amendment()
    amendment['source_text'] = amendment['source_text'].replace('Ngày thanh toán: 30/07/2026.',
        'Ngày thanh toán: 30/07/2026. Tỷ lệ: 1 cổ phiếu nhận 2.000 đồng.')
    assert amendment_details(amendment)['suggested_action'] is None
    assert analyze_history(payment_ledger(amendment), [2025], 'preview')['years'][0]['known_dps']['reason'] == 'unresolved_amendment'
    amendment = schedule_amendment(before='01/07/2026')
    assert analyze_history(payment_ledger(amendment), [2025], 'preview')['years'][0]['known_dps']['reason'] == 'unresolved_amendment'


def test_payment_change_cannot_be_manually_marked_as_identity_metadata():
    source = payment_ledger(schedule_amendment())
    with pytest.raises(ValueError, match='Nội dung sửa'):
        validate_resolution(source['payload'], {'amendments': {'2': {'target_id': '1', 'action': 'metadata_only'}}})


def test_ex_date_is_read_only_when_explicit_not_derived_from_record_date():
    doc = html(text='Ngày giao dịch không hưởng quyền: 19/06/2026\n01 cổ phiếu được nhận 1.000 đồng')
    assert parse_notice(doc, 'SYN')['ex_date'] == '2026-06-19'
    assert parse_notice(html(), 'SYN')['ex_date'] is None


def test_rejected_statement_rows_are_not_reused_in_cash_preview():
    financial = report()
    financial['dataset_review']['decision'] = 'rejected'
    financial['dataset_approved'] = False
    inputs = analyze_dividends([financial], mode='preview')['points'][0]['inputs']
    assert inputs['capex']['reason'] == inputs['distribution']['reason'] == 'rejected'


def test_dividend_only_api_can_save_replay_and_keep_exact_source_version(pg, tmp_path):
    payload, _ = source_payload(tmp_path)
    first = store_collection(payload, tmp_path, pg)
    review_collection(pg, first, 0, 'approved', 'Synthetic tester', 'Synthetic source review',
                      {'complete_years': [2025], 'basis_complete': True})
    reader = ReportReader(pg, tmp_path)
    selection = {'kind': 'dividend', 'mode': 'approved', 'run_ids': [], 'dividend_collection_id': first}
    with TestClient(create_app(None, reader)) as client:
        response = client.post('/api/analytics', json=selection)
        assert response.status_code == 200
        output = response.json()
        assert output['history']['years'][1]['known_dps']['value'] == '1000'
        assert output['history']['years'][1]['annual_dps']['value'] is None
        assert not output['history']['years'][1]['coverage_confirmed']
        saved = client.post('/api/dividend-analyses', json={'selection': selection,
            'expected_snapshot': output['snapshot_id'], 'note': 'Synthetic dividend-only analysis'})
        assert saved.status_code == 201
        newer = deepcopy(payload)
        newer['as_of'] = '2026-10-18'
        second = store_collection(newer, tmp_path, pg)
        assert second != first
        assert client.post('/api/analytics', json=selection).json() == output
        stored = client.get('/api/dividend-analyses/' + str(saved.json()['id'])).json()
        assert stored['analysis'] == output
        assert client.post('/api/analytics', json={'kind': 'analysis', 'run_ids': []}).status_code == 422
        assert client.post('/api/analytics', json={'kind': 'dividend', 'run_ids': []}).status_code == 422
        bad = {**selection, 'dividend_collection_id': second, 'run_ids': [-1]}
        assert client.post('/api/analytics', json=bad).status_code == 422


def test_invalid_new_schedule_before_record_date_is_not_applied():
    output = analyze_history(payment_ledger(schedule_amendment(after='01/06/2026')), [2025], 'preview')
    assert output['automatic_payment_amendments'] == {}
    assert output['years'][0]['known_dps']['reason'] == 'unresolved_amendment'


def test_cash_readiness_is_independent_of_dividend_ledger():
    output = analyze_dividends([report()])
    checks = {r['function']: r for r in output['data_requirements']}
    assert checks['F05.3']['status'] == 'available'
    assert checks['F05.1']['reason'] == 'missing_dividend_event_ledger'
    partial = report(distribution='')
    checks = {r['function']: r for r in analyze_dividends([partial])['data_requirements']}
    assert checks['F05.3']['status'] == 'partial'


def test_legacy_vsd_registration_and_credit_dates_stay_separate_from_basis():
    registered = parse_notice(html('Cấp Giấy chứng nhận đăng ký chứng khoán thay đổi',
        'Đã đăng ký bổ sung chứng khoán tại VSD kể từ ngày 13/07/2022'), 'SYN')
    assert registered['registration_date'] == '2022-07-13'
    assert registered['basis_effective_date'] is None
    credited = parse_notice(html('Thông báo ngày hạch toán của cổ phiếu thay đổi niêm yết',
        'Ngày giao dịch chính thức: 26/07/2022\n'
        'VSD đề nghị thực hiện hạch toán chứng khoán SYN từ tài khoản chờ giao dịch vào ngày 26/7/2022.'), 'SYN')
    assert credited['credit_date'] == credited['trading_date'] == '2022-07-26'
    assert credited['basis_effective_date'] is None


@pytest.mark.parametrize('change', ['foreign_hash', 'foreign_url', 'duplicate_id', 'other_issuer'])
def test_collection_cannot_attach_unrelated_source_or_duplicate_notice(pg, tmp_path, change):
    payload, _ = source_payload(tmp_path)
    if change == 'foreign_hash': payload['notices'][0]['source']['sha256'] = 'b' * 64
    if change == 'foreign_url': payload['notices'][0]['source']['url'] = 'https://example.invalid/other'
    if change == 'duplicate_id': payload['notices'].append(deepcopy(payload['notices'][0]))
    if change == 'other_issuer': payload['notices'][0]['ticker'] = 'OTHER'
    with pytest.raises(ValueError):
        store_collection(payload, tmp_path, pg)
