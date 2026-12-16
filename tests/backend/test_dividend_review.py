"""Đối chiếu bản sửa trên tình huống tổng hợp; không duyệt dữ liệu doanh nghiệp thật."""
from copy import deepcopy

import pytest

from backend.dividends.review import amendment_details, review_suggestions
from backend.storage.dividends import validate_resolution


def payload(after=None):
    before = 'Địa điểm thực hiện: xuất trình chứng minh nhân dân từ ngày 23/05/2025.'
    after = after or 'Địa điểm thực hiện: xuất trình căn cước công dân/căn cước từ ngày 23/05/2025.'
    return {'ticker': 'SYN', 'start_year': 2024, 'end_year': 2025, 'notices': [
        {'notice_id': '1', 'ticker': 'SYN', 'kind': 'cash_dividend', 'published_date': '2025-04-29'},
        {'notice_id': '2', 'ticker': 'SYN', 'kind': 'amendment', 'published_date': '2025-05-08',
         'source_text': 'Căn cứ công văn ngày 07/05/2025\n'
                        'Thông tin đã thông báo tại Thông báo số 123/TB-CNVSDC ngày 29/04/2025:\n'
                        f'- {before}\n- Thông tin điều chỉnh:\n- {after}\n'
                        'Lý do: điều chỉnh giấy tờ.\n'
                        'Các nội dung khác tại Thông báo số 123/TB-CNVSDC ngày 29/04/2025 không thay đổi.'}]}


def test_suggestion_uses_formal_reference_and_preserves_source_and_decision():
    data = payload()
    original = deepcopy(data)
    suggestion = review_suggestions(data)['2']
    assert suggestion['target_id'] == '1'
    assert suggestion['suggested_action'] == 'metadata_only'
    assert suggestion['reference_dates'] == ['2025-04-29']
    assert 'chứng minh nhân dân' in suggestion['before']
    assert 'căn cước công dân/căn cước' in suggestion['after']
    assert data == original
    assert 'review' not in data


@pytest.mark.parametrize('change', [
    'Địa điểm thực hiện: xuất trình căn cước công dân/căn cước từ ngày 30/05/2025.',
    'Ngày thanh toán: 30/05/2025.',
    'Tỷ lệ thực hiện: 1 cổ phiếu nhận 3.000 đồng.',
    'Ngày đăng ký cuối cùng: 22/05/2025.',
])
def test_economic_or_date_changes_cannot_be_labeled_metadata(change):
    data = payload(change)
    assert review_suggestions(data)['2']['suggested_action'] is None
    with pytest.raises(ValueError, match='Nội dung sửa'):
        validate_resolution(data, {'amendments': {'2': {'target_id': '1', 'action': 'metadata_only'}}})


def test_ambiguous_or_absent_reference_does_not_choose_newest():
    data = payload()
    data['notices'].append({**data['notices'][0], 'notice_id': '3'})
    assert review_suggestions(data)['2']['target_id'] is None
    data['notices'][0]['published_date'] = '2025-05-23'
    data['notices'][2]['published_date'] = '2025-05-07'
    assert review_suggestions(data)['2']['candidate_ids'] == []


def test_reference_cannot_match_another_issuer_or_later_notice():
    data = payload()
    data['notices'][0]['ticker'] = 'OTHER'
    assert review_suggestions(data)['2']['target_id'] is None
    data['notices'][0]['ticker'] = 'SYN'
    data['notices'][1]['published_date'] = '2025-04-01'
    assert review_suggestions(data)['2']['target_id'] is None


def test_manual_target_must_match_explicit_reference():
    data = payload()
    data['notices'].append({**data['notices'][0], 'notice_id': '3', 'published_date': '2025-04-28'})
    with pytest.raises(ValueError, match='không khớp ngày'):
        validate_resolution(data, {'amendments': {'2': {'target_id': '3', 'action': 'metadata_only'}}})
    validate_resolution(data, {'amendments': {'2': {'target_id': '1', 'action': 'metadata_only'}}})


def test_legacy_source_without_structured_sections_has_no_action_guess():
    notice = {'source_text': 'Ngày thanh toán 23/05/2025; các nội dung khác không thay đổi.'}
    assert amendment_details(notice)['suggested_action'] is None
    assert amendment_details(notice)['reference_dates'] == []


def history_ledger(change=None, approved=False):
    data = payload(change)
    data.update(as_of='2026-10-19', catalog_complete=True, pages_visited=1,
                expected_pages=1, catalog_count=2, security_url='https://example.invalid', retrieved_at='2026-10-19')
    data['notices'][0].update(record_date='2025-05-15', components=[{'profit_year': 2024, 'dps_vnd': '2000'}],
                              source={'url': 'https://example.invalid/1'}, reasons=[], parse_status='parsed')
    data['notices'][1].update(components=[], reasons=['unresolved_amendment'], parse_status='needs_resolution',
                              reference_dates=['2025-04-29'])
    return {'id': 1, 'sha256': 'synthetic', 'payload': data,
            'review': {'decision': 'approved', 'resolution': {}} if approved else None,
            'review_revision': 1 if approved else 0}


def test_verified_identity_correction_unblocks_observed_total_but_not_annual_or_review():
    from backend.dividends.history import analyze_history
    entry = history_ledger()
    original = deepcopy(entry)
    history = analyze_history(entry, [2024], 'preview')
    year = history['years'][0]
    assert year['known_dps']['value'] == '2000'
    assert year['annual_dps']['value'] is None
    assert year['annual_dps']['reason'] == 'annual_coverage_not_confirmed'
    assert year['payout_percent']['value'] is None
    assert history['automatic_metadata_amendments']['2']['target_id'] == '1'
    assert analyze_history(entry, [2024], 'approved')['years'][0]['known_dps']['reason'] == 'not_approved'
    assert entry == original


def test_correction_with_changed_payment_or_ambiguous_target_still_blocks_total():
    from backend.dividends.history import analyze_history
    entry = history_ledger('Ngày thanh toán: 30/05/2025.')
    assert analyze_history(entry, [2024], 'preview')['years'][0]['known_dps']['reason'] == 'unresolved_amendment'
    entry = history_ledger()
    entry['payload']['notices'].append({**entry['payload']['notices'][0], 'notice_id': '3'})
    assert analyze_history(entry, [2024], 'preview')['years'][0]['known_dps']['reason'] == 'unresolved_amendment'


def test_explicit_review_cancellation_overrides_automatic_identity_classification():
    from backend.dividends.history import analyze_history
    entry = history_ledger(approved=True)
    entry['review']['resolution']['amendments'] = {'2': {'target_id': '1', 'action': 'cancel'}}
    history = analyze_history(entry, [2024], 'approved')
    assert history['automatic_metadata_amendments'] == {}
    assert history['years'][0]['known_dps']['reason'] == 'no_cash_notice_not_zero'
