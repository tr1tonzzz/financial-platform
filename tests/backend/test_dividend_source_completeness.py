"""Nguồn có dữ liệu nhưng parser chưa đọc đủ; không suy dữ liệu để lấp ô trống."""
from copy import deepcopy
import hashlib

import pytest

from backend.extraction.dividends import parse_notice_text, field_date
from backend.dividends import analyze_dividends
from backend.storage.dividends import reparse_collection, store_collection, read_collection, review_collection
from test_dividend_history import ledger, notice, pg
from test_dividends import eps_report


@pytest.mark.parametrize('ticker', ['SYN', 'OTHER'])
def test_registration_of_securities_is_not_an_amendment_to_cash_dividends(ticker):
    n = parse_notice_text('Số lượng chứng khoán tăng: 1.234 Cổ phiếu\n'
                          'Số lượng chứng khoán hiện tại: 12.345 Cổ phiếu\n'
                          'Lý do: Phát hành cổ phiếu theo chương trình lựa chọn cho người lao động trong công ty',
                          ticker, f'{ticker}: Điều chỉnh thông tin số lượng chứng khoán đăng ký',
                          '2026-06-01', {'Mã chứng khoán': ticker})
    assert n['kind'] == 'share_registration' and 'unresolved_amendment' not in n['reasons']
    assert n['share_change']['nature'] == 'employee_issue'
    assert n['share_change']['additional_shares'] == '1234'
    assert n['share_change']['registered_shares_after'] == '12345'
    assert n['share_ratio'] is None and n['basis_effective_date'] is None
    cash = notice()
    source = ledger([cash, {**n, 'notice_id': 'registration'}])
    source['payload']['ticker'] = ticker
    cash['ticker'] = ticker
    output = analyze_dividends([], mode='preview', ledger=source)['history']['years'][1]
    assert output['known_dps']['value'] == '1000'
    assert output['reference_dps']['value'] == '1000'  # Chính đợt mốc, không quy đổi.
    assert output['reference_dps']['basis_method'] == 'same_entitlement_basis'
    assert output['payout_percent']['value'] is None  # ESOP vẫn cần đối chiếu với EPS.


def test_registration_aliases_keep_actual_counts_without_making_a_ratio():
    n = parse_notice_text('Số lượng chứng khoán bổ sung:\n1.001 Cổ phiếu\nTổng số lượng chứng khoán:\n11.001 Cổ phiếu',
                          'SYN', 'SYN: Chứng nhận điều chỉnh thông tin số lượng cổ phiếu đăng ký',
                          '2026-06-01', {'Mã chứng khoán': 'SYN'})
    assert n['share_change']['additional_shares'] == '1001'
    assert n['share_change']['registered_shares_after'] == '11001'
    assert n['share_ratio'] is None


@pytest.mark.parametrize('status,when', [('requires_review', '2026-07-01'), ('after_cutoff', '2027-07-01'),
                                      ('inconsistent_dates', '2026-05-01')])
def test_basis_candidates_use_exact_record_date_without_confirming_a_basis(status, when):
    from backend.dividends.review import basis_evidence_candidates
    free = {**notice(), 'kind': 'free_share_issue'}
    credit = {**notice('credit'), 'kind': 'share_credit', 'credit_date': when, 'trading_date': when}
    unrelated = {**credit, 'notice_id': 'other', 'record_date': '2026-06-21'}
    foreign = {**credit, 'notice_id': 'foreign', 'ticker': 'OTHER'}
    canceled = {**credit, 'notice_id': 'canceled', 'effective_status': 'canceled'}
    original = deepcopy([free, credit, unrelated, foreign, canceled])
    output = basis_evidence_candidates(original, 'SYN', '2026-10-20')
    assert [e['notice_id'] for e in output['1']] == ['credit']
    assert output['1'][0]['status'] == status
    assert 'basis_effective_date' not in output['1'][0]
    assert original == [free, credit, unrelated, foreign, canceled]


@pytest.mark.parametrize('prefix', ['', 'Dự kiến ngày ', 'bắt đầu từ ngày '])
def test_cash_only_generic_execution_date_is_a_schedule_not_paid_status(prefix):
    n = parse_notice_text('Mệnh giá: 10.000 đồng\nNgày đăng ký cuối cùng: 01/06/2026\n'
                          f'Thời gian thực hiện: {prefix}15/07/2026\n01 cổ phiếu nhận 1.000 đồng',
                          'SYN', 'SYN: Trả cổ tức năm 2025 bằng tiền', '2026-05-20', {'Mã chứng khoán': 'SYN'})
    assert n['scheduled_payment_date'] == '2026-07-15'
    assert n['payment_status'] == 'scheduled' and n['confirmed_paid_at'] is None
    assert n['basis_effective_date'] is None


def test_numbered_cash_section_is_separate_from_meeting_and_stock_dates():
    n = parse_notice_text('Mệnh giá: 10.000 đồng\nNgày đăng ký cuối cùng: 01/06/2026\n'
        '1. Tham dự Đại hội đồng cổ đông\nThời gian thực hiện: 20/06/2026\n'
        '2. Trả cổ tức bằng tiền\n01 cổ phiếu nhận 1.000 đồng\nThời gian thực hiện: 15/07/2026\n'
        '3. Phát hành cổ phiếu từ nguồn vốn chủ sở hữu\nThời gian thực hiện: 20/08/2026\nTỷ lệ thực hiện: 10:1',
        'SYN', 'SYN: Trả cổ tức năm 2025 bằng tiền và phát hành cổ phiếu từ nguồn vốn chủ sở hữu',
        '2026-05-20', {'Mã chứng khoán': 'SYN'})
    assert n['scheduled_payment_date'] == '2026-07-15'


def test_unscoped_meeting_date_and_conflicting_cash_schedules_are_not_guessed():
    for title, body in [
        ('Tham dự Đại hội đồng cổ đông và tạm ứng cổ tức năm 2025 bằng tiền', 'Thời gian thực hiện: 20/06/2026'),
        ('Trả cổ tức năm 2025 bằng tiền', 'Ngày thanh toán: 15/07/2026\nNgày thanh toán: 20/07/2026\nThời gian thực hiện: 30/07/2026'),
    ]:
        n = parse_notice_text(body, 'SYN', 'SYN: '+title, '2026-05-20', {'Mã chứng khoán': 'SYN'})
        assert n['scheduled_payment_date'] is None
    assert field_date('Ngày thanh toán: 31/02/2026', 'Ngày thanh toán') is None


@pytest.mark.parametrize('mode', ['approved', 'preview'])
def test_comparative_eps_and_cash_cells_keep_their_actual_source_and_do_not_invent_missing_cfo(mode):
    r = eps_report(year=2025, comparative='432')
    original = deepcopy(r)
    output = analyze_dividends([r], mode=mode, requested_years=[2024, 2025], ledger=ledger(approved=True))
    y = output['history']['years'][0]
    assert y['basic_eps']['value'] == '432'
    assert y['basic_eps']['source_column_role'] == 'comparative'
    assert y['basic_eps']['source_fiscal_year'] == 2025
    assert 'comparative_eps_source' in y['basic_eps']['warnings']
    assert y['basic_eps']['evidence']['columns'][0]['fiscal_year'] == 2024
    assert output['points'][0]['run_id'] == r['run_id']
    assert output['points'][0]['source_column_role'] == 'comparative'
    assert output['points'][0]['inputs']['cfo']['reason'] == 'missing_financial_row'
    assert output['points'][0]['inputs']['distribution']['value'] == '999'
    assert r == original


@pytest.mark.parametrize('value', ['0', ''])
def test_known_original_eps_is_never_overwritten_by_comparative(value):
    output = analyze_dividends([eps_report(year=2024, value=value), eps_report(year=2025, comparative='999')],
                               mode='preview', ledger=ledger(approved=True))
    eps = output['history']['years'][0]['basic_eps']
    assert eps['value'] == (value or None)
    assert eps['source_column_role'] == 'current'
    assert eps['comparative_check']['comparative']['value'] == '999'


def test_unidentified_comparative_cell_does_not_claim_an_ssc_eps_source():
    r = eps_report()
    r['statements'] = []
    output = analyze_dividends([r], ledger=ledger(approved=True), requested_years=[2024, 2025])
    eps = output['history']['years'][0]['basic_eps']
    assert eps['value'] is None and eps['reason'] == 'missing_basic_eps'
    assert 'comparative_eps_source' not in eps.get('warnings', [])


def test_comparative_eps_respects_approval_and_publication_cutoff():
    r = eps_report(approved=False, comparative='432')
    assert analyze_dividends([r], ledger=ledger(approved=True), requested_years=[2024, 2025])['history']['years'][0]['basic_eps']['value'] is None
    assert analyze_dividends([r], mode='preview', ledger=ledger(approved=True), requested_years=[2024, 2025])['history']['years'][0]['basic_eps']['value'] == '432'
    r = eps_report(comparative='432')
    r['source']['published_at'] = '01/01/2027'
    source = ledger([notice(year=2024)], approved=True)
    y = analyze_dividends([r], ledger=source, requested_years=[2024, 2025])['history']['years'][0]
    assert y['payout_percent']['value'] is None
    assert 'eps_source_after_cutoff' in y['payout_percent']['blockers']


def test_all_known_eps_source_issues_are_visible_before_coverage_approval():
    old = eps_report(year=2024, value='400')
    new = eps_report(year=2025, comparative='500')
    old['source']['published_at'] = '01/01/2027'
    output = analyze_dividends([old, new], mode='preview', ledger=ledger([notice(year=2024)]))
    blockers = output['history']['years'][0]['payout_percent']['blockers']
    assert {'share_basis_not_confirmed',
            'conflicting_eps_versions', 'eps_source_after_cutoff'} <= set(blockers)
    assert 'annual_coverage_not_confirmed' not in blockers
    assert 'annual_coverage_not_confirmed' in output['history']['years'][0]['reference_dps']['warnings']
    requirement = next(item for item in output['data_requirements'] if item['function'] == 'F05.5')
    assert {'conflicting_eps_versions', 'eps_source_after_cutoff'} <= {item['reason'] for item in requirement['blockers']}


def source_for_reparse(tmp_path):
    raw = '''<h3 class="title-category">SYN: Trả cổ tức năm 2025 bằng tiền</h3>
<div class="time-newstcph">01/06/2026</div><div class="content-category">
<div class="row"><div class="item-info">Mã chứng khoán:</div><div class="item-info">SYN</div></div>
<p>01 cổ phiếu nhận 1.000 đồng</p></div>'''.encode('utf-8')
    sha = hashlib.sha256(raw).hexdigest()
    path = tmp_path/'data/raw/vsdc'/f'{sha}.html'
    path.parent.mkdir(parents=True)
    path.write_bytes(raw)
    p = ledger()['payload']
    ref = {'url': 'https://example.invalid/notice', 'sha256': sha, 'path': str(path.relative_to(tmp_path))}
    p['provenance'] = [ref]
    p['notices'][0]['source'] = {k: ref[k] for k in ['url', 'sha256']}
    return p, path


def test_reparse_keeps_raw_and_old_approval_and_creates_pending_version(pg, tmp_path):
    payload, path = source_for_reparse(tmp_path)
    first = store_collection(payload, tmp_path, pg)
    approval = review_collection(pg, first, 0, 'approved', 'Tester', 'Synthetic review', {})
    before = path.read_bytes()
    second = reparse_collection(pg, first, tmp_path)
    with pg() as db:
        old = read_collection(db, 'SYN', first)
        new = read_collection(db, 'SYN', second)
    assert old['payload'] == payload and old['review']['id'] == approval['id']
    assert new['review'] is None and second != first
    assert new['payload']['retrieved_at'] == payload['retrieved_at']
    assert new['payload']['reprocessing']['parent_collection_id'] == first
    assert new['payload']['notices'][0]['components'][0]['dps_vnd'] == '1000'
    assert path.read_bytes() == before


def test_reparse_rejects_tampered_raw_before_creating_any_version(pg, tmp_path):
    payload, path = source_for_reparse(tmp_path)
    first = store_collection(payload, tmp_path, pg)
    path.write_bytes(b'tampered')
    with pytest.raises(ValueError, match='hash'):
        reparse_collection(pg, first, tmp_path)
    with pg() as db:
        assert read_collection(db, 'SYN')['id'] == first


@pytest.mark.parametrize('defect', ['incomplete', 'page_mismatch', 'zero_pages', 'count_mismatch', 'duplicate'])
def test_storage_rejects_false_rights_index_completeness_before_opening_database(tmp_path, defect):
    payload, _ = source_for_reparse(tmp_path)
    item = {'notice_id': '1', 'record_date': '2026-06-20'}
    index = {'complete': True, 'pages_visited': 1, 'expected_pages': 1, 'record_count': 1, 'records': [item]}
    if defect == 'incomplete': index['complete'] = False
    if defect == 'page_mismatch': index['expected_pages'] = 2
    if defect == 'zero_pages': index['pages_visited'] = index['expected_pages'] = 0
    if defect == 'count_mismatch': index['record_count'] = 2
    if defect == 'duplicate': index['records'] = [item, item]; index['record_count'] = 2
    payload['rights_index'] = index
    with pytest.raises(ValueError, match='Danh mục thực hiện quyền'):
        store_collection(payload, tmp_path, None)


def test_rights_index_date_disagreement_is_preserved_without_overwriting_either_source():
    from backend.extraction.dividends import rights_index_differences
    index = {'records': [{'notice_id': '1', 'record_date': '2026-06-21'}]}
    notices = [notice(record='2026-06-20')]
    original = deepcopy((index, notices))
    assert rights_index_differences(index, notices) == [
        {'notice_id': '1', 'index_record_date': '2026-06-21', 'notice_record_date': '2026-06-20'}]
    assert original == (index, notices)


def test_rights_index_issues_remain_visible_in_both_history_and_timeline_requirements():
    source = ledger(approved=True)
    source['payload']['rights_index'] = {'complete': True, 'pages_visited': 1, 'expected_pages': 1,
        'record_count': 1, 'records': [{'notice_id': '1', 'record_date': '2026-06-21'}], 'additional_notice_ids': [],
        'mismatches': [{'notice_id': '1', 'index_record_date': '2026-06-21', 'notice_record_date': '2026-06-20'}]}
    output = analyze_dividends([eps_report()], ledger=source)
    for item in output['data_requirements']:
        if item['function'] in {'F05.1', 'F05.2'}:
            assert any(check['reason'] == 'rights_index_record_date_mismatch' for check in item['source_checks'])
            assert any('danh mục thực hiện quyền' in fact for fact in item['facts'])
