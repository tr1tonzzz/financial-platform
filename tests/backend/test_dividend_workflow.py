"""Luồng số trích → tổng năm → phép tính; chỉ duyệt dữ liệu giả trong schema tạm."""
from copy import deepcopy
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.service import ReportReader
from backend.dividends.history import analyze_history
from backend.dividends.events import review_plan
from backend.dividends.review import validate_resolution
from backend.storage.dividends import store_collection, read_collection, review_collection
from test_dividend_history import pg, source_payload, ledger, notice


@pytest.mark.parametrize('mode', ['approved', 'preview'])
@pytest.mark.parametrize('eps_value, interpreted', [('500', True), ('1000', False), ('2000', False), ('0', False)])
def test_payout_interpretation_is_computed_with_the_result_on_server(mode, eps_value, interpreted):
    from backend.dividends import analyze_dividends
    from test_dividends import eps_report
    result = analyze_dividends([eps_report(value=eps_value)], mode=mode, ledger=ledger(approved=True))
    payout = result['history']['years'][0]['payout_percent']
    assert bool(payout['interpretation']) == interpreted


@pytest.mark.parametrize('mode, expected', [('approved', ['yes']), ('preview', ['yes', 'pending'])])
def test_server_timeline_uses_effective_review_and_selected_profit_years(mode, expected):
    from backend.dividends.history import payment_timeline
    sources = [
        {**notice('yes'), 'review_status': 'approved'},
        {**notice('pending'), 'review_status': 'pending_review'},
        {**notice('canceled'), 'review_status': 'approved', 'effective_status': 'canceled'},
        {**notice('old', year=2024), 'review_status': 'approved'},
        {**notice('rejected'), 'review_status': 'rejected'},
    ]
    original = deepcopy(sources)
    rows = payment_timeline(sources, [2025], mode)
    assert {c['notice_id'] for c in rows} == set(expected)
    assert sources == original


def test_annual_proof_suggestions_compare_all_sources_without_auto_approval():
    from backend.dividends.review import annual_policy_suggestions
    source = ledger()
    candidates = [
        {'profit_year': 2024, 'evidence_id': 'native', 'decision': 'cash_dividend_total', 'total_dps_vnd': '1200', 'method': 'pdf_text', 'page': 2},
        {'profit_year': 2024, 'evidence_id': 'ocr', 'decision': 'cash_dividend_total', 'total_dps_vnd': '1200', 'method': 'paddle_detection_vietocr', 'page': 1},
        {'profit_year': 2025, 'evidence_id': 'first', 'decision': 'cash_dividend_total', 'total_dps_vnd': '1400', 'method': 'pdf_text', 'page': 1},
        {'profit_year': 2025, 'evidence_id': 'second', 'decision': 'cash_dividend_total', 'total_dps_vnd': '1600', 'method': 'pdf_text', 'page': 1},
    ]
    original = deepcopy((source, candidates))
    assert annual_policy_suggestions(source['payload'], document_candidates=candidates) == {
        '2024': {'decision': 'cash_dividend_total', 'evidence_id': 'native'}}
    assert (source, candidates) == original and source['review'] is None
    source['payload']['notices'][0]['source_text'] = 'Tổng mức cổ tức bằng tiền năm 2024: 1.300 đồng/cổ phiếu.'
    assert annual_policy_suggestions(source['payload'], document_candidates=candidates) == {}
    source['payload']['notices'][0]['source_text'] = 'Tổng mức cổ tức bằng tiền năm 2024: 1.200 đồng/cổ phiếu.'
    assert annual_policy_suggestions(source['payload'], document_candidates=candidates)['2024'] == {
        'decision': 'cash_dividend_total', 'evidence_id': 'native'}
    assert annual_policy_suggestions(source['payload'], document_candidates=[]) == {}


@pytest.mark.parametrize('value, status, required', [('0', None, True), ('50', 'verified', False), (None, None, False)])
def test_saved_payout_compatibility_is_server_metadata_not_a_snapshot_rewrite(value, status, required):
    from backend.dividends import saved_analysis_compatibility
    payload = {'history': {'years': [{'payout_percent': {'value': value}, 'payout_basis': {'status': status}}]}}
    original = deepcopy(payload)
    assert saved_analysis_compatibility(payload)['requires_recalculation'] is required
    assert payload == original


def with_total(tmp_path, amount='1000'):
    payload, _ = source_payload(tmp_path)
    payload['notices'][0]['source_text'] = payload['notices'][0].get('source_text', '') + f'\nTổng mức cổ tức bằng tiền năm 2025: {amount} đồng/cổ phiếu.'
    return payload


def policy(amount='1000'):
    return {'2025': {'decision': 'cash_dividend_total', 'notice_id': '1', 'total_dps_vnd': amount}}


def test_annual_confirmation_requires_source_total_but_not_stock_basis_dates(pg, tmp_path):
    payload = with_total(tmp_path)
    stock = {'notice_id': 'stock', 'ticker': 'SYN', 'title': 'Synthetic stock issue',
             'kind': 'free_share_issue', 'published_date': '2026-01-01', 'record_date': '2026-02-01',
             'share_ratio': {'factor': '1.2'}, 'components': [], 'parse_status': 'needs_resolution',
             'reasons': ['missing_confirmed_basis_effective_date'], 'source': payload['notices'][0]['source']}
    payload['notices'].append(stock)
    identifier = store_collection(payload, tmp_path, pg)
    with pg() as db:
        unreviewed = read_collection(db, 'SYN', identifier)
    assert unreviewed['suggested_annual_cash_policies'] == {}
    assert unreviewed['review'] is None
    before = deepcopy(payload)
    decision = review_collection(pg, identifier, 0, 'approved', 'Synthetic reviewer', 'Checked source total',
                                 {'annual_cash_policies': policy()}, review_scope='all')
    assert decision['resolution']['complete_years'] == [2025]
    assert not decision['resolution'].get('basis_complete')
    with pg() as db:
        saved = read_collection(db, 'SYN', identifier)
    row = analyze_history(saved, [2025], 'approved')['years'][0]
    assert row['known_dps']['value'] == row['annual_dps']['value'] == '1000'
    assert row['reference_dps']['value'] == '1000'
    assert row['reference_dps']['basis_method'] == 'same_entitlement_basis'
    calendar = analyze_history(saved, [2025], 'approved', reference='2026-10-17')['years'][0]
    assert calendar['reference_dps']['reason'] == 'unresolved_share_basis_event'
    assert row['source_review_status'] == 'approved'
    assert payload == before == saved['payload']


@pytest.mark.parametrize('defect', ['no_total_source', 'foreign_notice'])
def test_invalid_annual_proof_never_creates_review(pg, tmp_path, defect):
    payload = with_total(tmp_path)
    proof = policy()
    if defect == 'no_total_source': payload['notices'][0]['source_text'] = 'Trả cổ tức còn lại năm 2025.'
    if defect == 'foreign_notice': proof['2025']['notice_id'] = 'foreign'
    identifier = store_collection(payload, tmp_path, pg)
    with pytest.raises(ValueError):
        review_collection(pg, identifier, 0, 'approved', 'Tester', 'Synthetic', {'annual_cash_policies': proof}, review_scope='all')
    with pg() as db: assert read_collection(db, 'SYN', identifier)['review'] is None


def test_annual_mismatch_is_retained_without_promoting_completeness_or_blocking_source_review(pg, tmp_path):
    payload = with_total(tmp_path, '1200')
    identifier = store_collection(payload, tmp_path, pg)
    saved = review_collection(pg, identifier, 0, 'approved', 'Tester', 'Checked both source amounts',
                              {'annual_cash_policies': policy('1200')}, review_scope='all')
    assert saved['resolution']['complete_years'] == []
    with pg() as db: source = read_collection(db, 'SYN', identifier)
    row = analyze_history(source, [2025], 'approved')['years'][0]
    assert row['known_dps']['value'] == '1000' and row['source_review_status'] == 'approved'
    assert row['annual_confirmation']['total_dps_vnd'] == '1200'
    assert row['annual_coverage']['status'] == 'conflicting'
    assert row['annual_dps']['reason'] == 'annual_total_mismatch'


def test_partial_source_approval_shows_only_approved_installments_and_does_not_complete_year(pg, tmp_path):
    payload, _ = source_payload(tmp_path)
    second = notice('second', record='2026-07-20', dps='200')
    second['source'] = payload['notices'][0]['source']
    payload['notices'].append(second)
    identifier = store_collection(payload, tmp_path, pg)
    review_collection(pg, identifier, 0, 'approved', 'Tester', 'One installment', {'notice_ids': ['1']}, review_scope='selected')
    with pg() as db: saved = read_collection(db, 'SYN', identifier)
    official = analyze_history(saved, [2025], 'approved')['years'][0]
    preview = analyze_history(saved, [2025], 'preview')['years'][0]
    assert official['known_dps']['value'] == '1000' and preview['known_dps']['value'] == '1200'
    assert official['known_dps']['warnings'] == ['partial_source_review']
    assert official['annual_dps']['value'] is None and not preview['coverage_confirmed']


def test_reference_is_not_collection_date_and_later_event_does_not_block_cash_review():
    cash = notice(record='2025-06-20')
    stock = {'notice_id': 'stock', 'kind': 'free_share_issue', 'title': 'Synthetic later issue',
             'published_date': '2026-09-01', 'record_date': '2026-09-22',
             'share_ratio': {'factor': '1.1'}, 'components': [], 'reasons': [], 'parse_status': 'parsed'}
    source = ledger([cash, stock], approved=True)
    first = analyze_history(source, [2025], 'approved')
    assert first['reference_basis_date'] == '2025-06-20'
    assert first['years'][0]['reference_dps']['value'] == '1000'
    later = analyze_history(source, [2025], 'approved', reference='2026-10-17')
    assert later['years'][0]['reference_dps']['reason'] == 'unresolved_share_basis_event'
    assert later['years'][0]['known_dps']['value'] == first['years'][0]['known_dps']['value']
    for date in ['2027-01-01', '2026-02-30']:
        with pytest.raises(ValueError): analyze_history(source, [2025], 'preview', reference=date)


def test_historical_credit_date_or_unrelated_source_date_cannot_become_market_basis():
    n = notice(); n.update(kind='mixed', share_ratio={'factor': '1.2'},
                          source_text='Ngày đăng ký cuối cùng: 20/06/2026\nNgày hạch toán: 01/07/2026')
    source = ledger([n], approved=True)
    resolution = {'workflow_version': 2, 'basis_events': {'1': {
        'effective_date': '2026-07-01', 'evidence_notice_id': '1', 'date_kind': 'credit_date'}}}
    with pytest.raises(ValueError, match='GDKHQ'):
        validate_resolution(source['payload'], resolution)


def test_review_plan_endpoint_is_read_only_and_all_review_is_bound_to_displayed_items(pg, tmp_path):
    payload, _ = source_payload(tmp_path)
    identifier = store_collection(payload, tmp_path, pg)
    with TestClient(create_app(None, ReportReader(pg, tmp_path))) as client:
        plan = client.post(f'/api/dividend-collections/{identifier}/review-plan', json={})
        assert plan.status_code == 200 and plan.json()['review_plan']['notice_ids'] == ['1']
        assert client.get(f'/api/dividend-collections/{identifier}').json()['ledger']['review'] is None
        request = {'expected_revision': 0, 'decision': 'approved', 'reviewer': 'Tester', 'reason': 'Synthetic',
                   'review_scope': 'all', 'resolution': {'notice_ids': []}}
        assert client.post(f'/api/dividend-collections/{identifier}/reviews', json=request).status_code == 422
    assert review_plan(payload)['notice_ids'] == ['1']


@pytest.mark.parametrize('defect', [None, 'missing_ex_date', 'no_note_policy', 'unapproved_stock', 'unapproved_note', 'wrong_note_year'])
def test_bonus_payout_uses_source_note_policy_and_individually_rebased_installments(defect):
    from backend.dividends import analyze_dividends
    from test_dividends import eps_report
    stock = {'notice_id': 'stock', 'kind': 'free_share_issue', 'title': 'Synthetic bonus',
             'published_date': '2025-01-01', 'record_date': '2025-01-20', 'ex_date': '2025-01-19',
             'share_ratio': {'factor': '2'}, 'components': [], 'reasons': [], 'parse_status': 'parsed',
             'source': {'url': 'https://example.invalid/stock', 'sha256': 'b'*64}}
    source = ledger([notice(record='2025-01-10'), notice('second', record='2025-04-01'), stock], approved=True)
    source['payload']['notices'][1]['ex_date'] = '2025-03-31'
    r = eps_report()
    r['pipeline'] = 'pdf_financial_statements_v1'
    r['source']['context_status'] = 'verified_pdf_statements'
    r['processing'].update(all_pages_processed=True, extraction_method='paddle_detection_vietocr')
    note = {'fiscal_year': 2025, 'method': 'annual_bonus_restatement', 'pdf_page_index': 4,
            'entries': [{'text': 'EPS điều chỉnh cho cổ phiếu thưởng phát hành trong năm'}]}
    r['statements'].append({'key':'EPS-NOTE-5','statement_type':'eps_note','review_status':'approved',
                            'metadata':{'applicable':True,'share_adjustment_policy':note},'lines':[]})
    if defect == 'missing_ex_date': stock.pop('ex_date')
    if defect == 'no_note_policy': r['statements'].pop()
    if defect == 'unapproved_stock': source['review']['resolution']['notice_ids'] = ['1', 'second']
    if defect == 'unapproved_note': r['statements'][-1]['review_status'] = 'source_unreviewed'
    if defect == 'wrong_note_year': note['fiscal_year'] = 2024
    output = analyze_dividends([r], ledger=source)['history']['years'][0]
    assert output['annual_dps']['value'] == '2000'
    if defect:
        assert output['payout_percent']['value'] is None
    else:
        assert output['payout_basis']['method'] == 'source_eps_note_and_bonus_chain'
        assert output['payout_basis']['numerator_dps'] == '1500'
        assert output['payout_percent']['value'] == '300'


def test_source_delta_highlights_changes_without_inheriting_old_approval(pg, tmp_path):
    payload, _ = source_payload(tmp_path)
    first = store_collection(payload, tmp_path, pg)
    review_collection(pg, first, 0, 'approved', 'Tester', 'Synthetic first review', {}, review_scope='all')
    current = deepcopy(payload)
    current['retrieved_at'] = '2026-10-20T06:00:00Z'
    second = store_collection(current, tmp_path, pg)
    with pg() as db: unchanged = read_collection(db, 'SYN', second)
    assert unchanged['review'] is None
    assert unchanged['source_changes']['unchanged_notice_ids'] == ['1']
    current['notices'][0]['components'][0]['dps_vnd'] = '1200'
    third = store_collection(current, tmp_path, pg)
    with pg() as db: changed = read_collection(db, 'SYN', third)
    assert changed['review'] is None
    assert changed['source_changes']['changed_notice_ids'] == ['1']


def test_cash_and_stock_on_same_record_date_use_pre_issue_cash_basis():
    from decimal import Decimal, localcontext
    n = notice(record='2025-06-13')
    n.update(kind='mixed', published_date='2025-06-01', ex_date='2025-06-12', share_ratio={'factor':'1.2'})
    row = analyze_history(ledger([n], approved=True), [2025], 'approved')['years'][0]
    assert row['known_dps']['value'] == row['annual_dps']['value'] == '1000'
    assert row['reference_dps']['value'] == '1000'
    assert row['reference_dps']['basis_method'] == 'same_entitlement_basis'
    row = analyze_history(ledger([n], approved=True), [2025], 'approved', reference='2025-06-13')['years'][0]
    with localcontext() as precision:
        precision.prec = 64
        assert Decimal(row['reference_dps']['value']) == Decimal(1000) / Decimal('1.2')
    assert row['basis_chain'][0]['chain'] == ['1']


@pytest.mark.parametrize('factor', ['0', '1', '-2', 'NaN', 'Infinity', 'not a number'])
def test_invalid_share_factors_remain_unknown_instead_of_crashing_or_imputing_one(factor):
    n = notice(record='2025-06-13')
    n.update(kind='mixed', published_date='2025-06-01', ex_date='2025-06-12', share_ratio={'factor':factor})
    row = analyze_history(ledger([n], approved=True), [2025], 'preview', reference='2025-06-13')['years'][0]
    assert row['reference_dps']['value'] is None
    assert row['reference_dps']['reason'] == 'unresolved_share_basis_event'


@pytest.mark.parametrize('text', [
    'Tổng mức cổ tức đợt 1 bằng tiền năm 2025: 1.000 đồng/cổ phiếu.',
    'Tổng mức cổ tức bằng tiền năm 2025 dự kiến là 1.000 đồng/cổ phiếu.',
    'Tổng mức cổ tức bằng tiền năm 2024 và năm 2025: 1.000 đồng/cổ phiếu.',
    'Cổ tức còn lại năm 2025 bằng tiền: 1.000 đồng/cổ phiếu.',
])
def test_installment_plan_or_multiple_years_cannot_prove_annual_total(text):
    from backend.extraction.dividends import annual_cash_totals
    assert annual_cash_totals(text, '10000') == []


def test_esop_trading_notice_is_not_ignored_without_explicit_unlock_evidence():
    from backend.dividends.basis import relevant_events
    n = {'notice_id':'employee', 'kind':'share_credit', 'record_date':None, 'published_date':'2025-02-01',
         'share_change':{'nature':'employee_issue'}, 'source_text':'Phát hành ESOP cho người lao động'}
    assert relevant_events([n], '2025-01-01', '2025-12-31', 'SYN') == [n]
    n['source_text'] = 'Cổ phiếu ESOP hết thời hạn hạn chế chuyển nhượng.'
    assert relevant_events([n], '2025-01-01', '2025-12-31', 'SYN') == []


@pytest.mark.parametrize('ticker', ['SYN', 'NEW1'])
def test_explicit_restricted_esop_account_transfer_is_trading_status_only(ticker):
    from backend.dividends.basis import relevant_events, share_event_effect
    from backend.dividends.events import resolve_events
    n = notice()
    n.update(ticker=ticker, kind='share_credit', record_date=None, components=[],
             share_ratio=None, share_change={'nature': 'employee_issue'}, trading_date='2028-05-10',
             source_text='Thực hiện hạch toán từ tài khoản chứng khoán chờ giao dịch\n'
             'sang tài khoản chứng khoán giao dịch. Chứng khoán hạn chế chuyển nhượng chỉ '
             'được phép giao dịch sau khi TCPH điều chỉnh loại chứng khoán hạn chế chuyển nhượng.')
    original = deepcopy(n)
    assert share_event_effect(n)['kind'] == 'trading_status_change'
    assert len(share_event_effect(n)['evidence']) == 2
    assert relevant_events([n], '2025-01-01', '2025-12-31', ticker) == []
    source = ledger([n], approved=True)
    source['payload']['ticker'] = ticker
    timeline = resolve_events(source)['timeline']
    assert timeline[0]['share_effect']['kind'] == 'trading_status_change'
    assert timeline[0]['trading_date'] == '2028-05-10'
    assert n == original  # Phân loại không viết lại chứng từ hoặc ngày nguồn.


@pytest.mark.parametrize('mutation', [
    {'record_date': '2025-06-20'}, {'kind': 'share_registration'},
    {'share_ratio': {'factor': '1.1'}},
    {'share_change': {'nature': 'employee_issue', 'additional_shares': '100'}},
    {'share_change': {'nature': 'subscription'}},
    {'source_text': 'Chuyển từ tài khoản chứng khoán chờ giao dịch sang tài khoản chứng khoán giao dịch.'},
    {'source_text': 'Chứng khoán hạn chế chuyển nhượng chỉ được phép giao dịch sau khi TCPH điều chỉnh loại chứng khoán hạn chế chuyển nhượng.'},
    {'effective_source_text': 'Phát hành cổ phiếu ESOP.'},
])
def test_incomplete_or_issuance_evidence_does_not_bypass_share_basis(mutation):
    from backend.dividends.basis import relevant_events, share_event_effect
    n = {'notice_id': 'employee', 'kind': 'share_credit', 'record_date': None,
         'share_change': {'nature': 'employee_issue'}, 'published_date': '2025-02-01',
         'source_text': 'Cổ phiếu ESOP hết thời hạn hạn chế chuyển nhượng.', **mutation}
    assert share_event_effect(n) is None
    assert relevant_events([n], '2025-01-01', '2025-12-31', 'SYN') == [n]


def test_foreign_and_canceled_events_do_not_enter_share_basis_chain():
    from backend.dividends.basis import relevant_events
    n = {'notice_id': 'stock', 'kind': 'free_share_issue', 'published_date': '2025-02-01'}
    assert relevant_events([{**n, 'ticker': 'OTHER'}, {**n, 'effective_status': 'canceled'}],
                           '2025-01-01', '2025-12-31', 'SYN') == []


def test_pending_coverage_explains_missing_event_evidence_before_another_approval():
    from backend.dividends import analyze_dividends
    from test_dividends import eps_report
    stock = {'notice_id': 'stock', 'kind': 'free_share_issue', 'record_date': '2025-06-20',
             'published_date': '2025-06-01', 'share_ratio': {'factor': '1.2'},
             'reasons': [], 'parse_status': 'needs_resolution', 'components': []}
    source = ledger([notice(), stock], approved=True)
    source['review']['resolution']['basis_complete'] = False
    original = deepcopy(source)
    row = analyze_dividends([eps_report()], ledger=source)['history']['years'][0]
    assert row['payout_basis']['reason'] == 'share_basis_not_confirmed'
    assert row['payout_basis']['reconciliation_requirements'] == [
        {'notice_id': 'stock', 'reason': 'missing_confirmed_basis_effective_date'}]
    assert row['payout_percent']['value'] is None
    assert source == original


@pytest.mark.parametrize('mode', ['approved', 'preview'])
@pytest.mark.parametrize('ticker', ['SYN', 'NEW1'])
def test_announced_installments_and_ssc_eps_work_without_annual_policy_or_extra_documents(mode, ticker):
    from backend.dividends import analyze_dividends
    from test_dividends import eps_report
    report = eps_report()
    source = ledger(approved=True)
    report['ticker'] = source['payload']['ticker'] = ticker
    source['payload']['notices'][0]['ticker'] = ticker
    source['review']['resolution'].update(workflow_version=2, complete_years=[],
                                         annual_cash_policies={}, notice_ids=['1'])
    original = deepcopy((source, report))
    result = analyze_dividends([report], mode=mode, ledger=source)
    row = result['history']['years'][0]
    assert row['known_dps']['value'] == row['reference_dps']['value'] == '1000'
    assert row['annual_dps']['value'] is None and not row['coverage_confirmed']
    assert row['basic_eps']['value'] == '500'
    assert row['payout_percent']['value'] == '200'
    assert row['payout_percent']['calculation_scope'] == 'announced_installments'
    assert 'annual_coverage_not_confirmed' in row['payout_percent']['warnings']
    assert 'các đợt đã công bố' in row['payout_percent']['definition']
    assert row['payout_basis']['method'] == 'reviewed_stable_share_basis'
    assert all(r['status'] == 'available' for r in result['data_requirements'] if r['function'] in {'F05.1','F05.5'})
    assert (source, report) == original


def test_growth_on_announced_installments_keeps_scope_for_both_years():
    source = ledger([notice(year=2024, dps='800', record='2025-06-20'), notice('2')], approved=True)
    source['review']['resolution'].update(workflow_version=2, complete_years=[], annual_cash_policies={})
    rows = analyze_history(source, [2024,2025], 'approved')['years']
    assert [r['annual_dps']['value'] for r in rows] == [None,None]
    assert Decimal(rows[1]['changes']['growth']['value']) == 25
    assert rows[1]['changes']['growth']['calculation_scope'] == 'announced_installments'
    assert rows[1]['changes']['growth']['warnings'] == ['annual_coverage_not_confirmed']


def test_missing_eps_only_blocks_ratio_and_does_not_block_cash_or_identity_basis():
    source = ledger(approved=True)
    source['review']['resolution'].update(workflow_version=2, complete_years=[], annual_cash_policies={})
    row = analyze_history(source, [2025], 'approved')['years'][0]
    assert row['known_dps']['value'] == row['reference_dps']['value'] == '1000'
    assert row['payout_percent']['value'] is None
    assert 'missing_basic_eps' in row['payout_percent']['blockers']
    assert 'annual_coverage_not_confirmed' not in row['payout_percent']['blockers']


def test_unreviewed_installments_never_enter_the_approved_subset_ratio():
    from backend.dividends import analyze_dividends
    from test_dividends import eps_report
    source = ledger([notice(), notice('pending', dps='300', record='2026-08-01')], approved=True)
    source['review']['resolution'].update(workflow_version=2, complete_years=[], annual_cash_policies={}, notice_ids=['1'])
    row = analyze_dividends([eps_report()], mode='approved', ledger=source)['history']['years'][0]
    assert row['known_dps']['value'] == '1000'
    assert row['payout_percent']['value'] == '200'
    assert row['payout_percent']['calculation_scope'] == 'announced_installments'
    assert 'partial_source_review' in row['payout_percent']['warnings']


@pytest.mark.parametrize('defect,expected', [
    ('duplicate', 'conflicting_cash_notices'),
    ('invalid_cash', 'unresolved_notice'),
    ('amendment', 'unresolved_amendment'),
])
def test_partial_approval_does_not_hide_source_conflicts_or_pending_revisions(defect, expected):
    from backend.dividends import analyze_dividends
    from test_dividends import eps_report
    second = notice('pending', dps='300', record='2026-08-01')
    if defect == 'duplicate': second['record_date'] = '2026-06-20'
    if defect == 'invalid_cash': second['reasons'] = ['cash_ratio_amount_mismatch']
    if defect == 'amendment':
        second.update(kind='amendment', components=[], parse_status='needs_resolution',
                      source_text='Hủy thông báo trả cổ tức', reasons=['unresolved_amendment'])
    source = ledger([notice(), second], approved=True)
    source['review']['resolution'].update(workflow_version=2, complete_years=[], annual_cash_policies={}, notice_ids=['1'])
    for mode in ['approved', 'preview']:
        row = analyze_dividends([eps_report()], mode=mode, ledger=source)['history']['years'][0]
        assert row['known_dps']['reason'] == expected
        assert row['reference_dps']['value'] is None
        assert row['payout_percent']['value'] is None
        assert expected in row['payout_percent']['blockers']


def test_annual_reconciliation_is_independent_of_selected_review_subset():
    from backend.dividends import analyze_dividends
    from test_dividends import eps_report
    first, second = notice(), notice('pending', dps='300', record='2026-08-01')
    second['source_text'] = 'Tổng cổ tức tiền mặt năm 2025: 1.300 đồng/cổ phiếu.'
    source = ledger([first, second], approved=True)
    source['review']['resolution'].update(workflow_version=2, complete_years=[2025], notice_ids=['1'],
        annual_cash_policies={'2025': {'decision':'cash_dividend_total','notice_id':'pending','total_dps_vnd':'1300'}})
    row = analyze_dividends([eps_report()], mode='approved', ledger=source)['history']['years'][0]
    assert row['annual_reconciliation'] == {'source_total_dps':'1300','selected_total_dps':'1000',
        'confirmed_total_dps':'1300','status':'matched'}
    assert row['annual_coverage']['status'] != 'conflicting'
    assert row['known_dps']['value'] == '1000'
    assert row['annual_dps']['value'] is None
    assert row['payout_percent']['value'] == '200'
    assert row['calculation_scope'] == 'announced_installments'
