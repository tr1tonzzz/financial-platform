"""Duyệt cả giai đoạn trong một transaction, không duyệt dữ liệu doanh nghiệp thật."""
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.service import ReportReader
from backend.storage.dividends import store_collection, read_collection, review_collection
from test_dividend_history import pg, source_payload, notice


def two_years(tmp_path, ticker='NEW1'):
    payload, _ = source_payload(tmp_path)
    payload['ticker'] = ticker
    first = payload['notices'][0]
    first['ticker'] = ticker
    second = notice('2', year=2024, record='2025-06-20')
    second['ticker'] = ticker
    second['source'] = deepcopy(first['source'])
    payload['notices'].append(second)
    return payload


@pytest.mark.parametrize('ticker', ['VNM', 'HPG', 'FPT', 'PNJ', 'BID', 'NEW1'])
def test_bulk_review_approves_source_values_without_inventing_annual_or_basis_confirmation(pg, tmp_path, ticker):
    payload = two_years(tmp_path, ticker)
    identifier = store_collection(payload, tmp_path, pg)
    resolution = {}
    with TestClient(create_app(None, ReportReader(pg, tmp_path))) as client:
        response = client.post(f'/api/dividend-collections/{identifier}/reviews', json={
            'expected_revision': 0, 'decision': 'approved', 'reviewer': 'Synthetic tester',
            'reason': 'Synthetic full scope attestation', 'resolution': resolution, 'review_scope': 'all'})
    assert response.status_code == 201, response.text
    saved = response.json()['resolution']
    assert saved['complete_years'] == []
    assert not saved.get('basis_complete') and saved['review_scope'] == 'all'
    assert saved['notice_ids'] == ['1', '2'] and saved['workflow_version'] == 2
    assert resolution == {}  # Server expansion never mutates caller/source objects.
    with pg() as db:
        stored = read_collection(db, ticker, identifier)
        assert stored['payload'] == payload
        assert not any(row['coverage_confirmed'] for row in stored['review_summary'])
        assert all(row['source_review_status'] == 'approved' for row in stored['review_summary'])


@pytest.mark.parametrize('defect', ['no_cash', 'amendment', 'share_date', 'orphan', 'partial_catalog', 'cash_conflict'])
def test_bulk_review_keeps_missing_conditions_separate_from_valid_source_values(pg, tmp_path, defect):
    payload = two_years(tmp_path)
    if defect == 'no_cash': payload['notices'].pop()
    if defect == 'cash_conflict':
        duplicate = deepcopy(payload['notices'][0])
        duplicate['notice_id'] = 'duplicate'
        payload['notices'].append(duplicate)
    if defect in {'amendment', 'share_date', 'orphan'}:
        item = deepcopy(payload['notices'][0])
        item.update(notice_id='extra', components=[], reasons=[])
        item['kind'] = {'amendment': 'amendment', 'share_date': 'free_share_issue', 'orphan': 'share_registration'}[defect]
        if defect == 'share_date': item['share_ratio'] = {'factor': '1.2'}
        payload['notices'].append(item)
    identifier = store_collection(payload, tmp_path, pg)
    if defect == 'partial_catalog':
        # store_collection rejects incomplete sources; simulate an older persisted payload.
        from backend.storage.models import DividendCollection
        with pg.begin() as db:
            row = db.get(DividendCollection, identifier)
            row.payload = {**row.payload, 'catalog_complete': False}
    review_collection(pg, identifier, 0, 'approved', 'Tester', 'Synthetic check', {}, review_scope='all')
    with pg() as db:
        saved = read_collection(db, 'NEW1', identifier)
        assert saved['review']['resolution']['complete_years'] == []
        assert not saved['review']['resolution'].get('basis_complete')
        if defect == 'cash_conflict':
            assert saved['review']['resolution']['notice_ids'] == ['2']
            assert {n['notice_id'] for n in saved['review_plan']['excluded']} == {'1', 'duplicate'}
        if defect == 'amendment':
            assert 'extra' not in saved['review']['resolution']['notice_ids']


def test_partial_review_remains_explicit_and_does_not_claim_whole_scope(pg, tmp_path):
    identifier = store_collection(two_years(tmp_path), tmp_path, pg)
    review = review_collection(pg, identifier, 0, 'approved', 'Tester', 'One year only',
                               {'notice_ids': ['1']}, review_scope='selected')
    assert review['resolution']['complete_years'] == []
    assert not review['resolution'].get('basis_complete')
    assert review['resolution']['review_scope'] == 'selected'
    with pg() as db:
        rows = read_collection(db, 'NEW1', identifier)['review_summary']
        assert [y['coverage_confirmed'] for y in rows] == [False, False]
        assert [y['source_review_status'] for y in rows] == ['pending_review', 'approved']


def test_whole_scope_is_bound_to_revision_and_collection(pg, tmp_path):
    from backend.storage.reviews import ReviewConflict
    payload = two_years(tmp_path)
    first = store_collection(payload, tmp_path, pg)
    review = review_collection(pg, first, 0, 'approved', 'Tester', 'Synthetic', {}, review_scope='all')
    with pytest.raises(ReviewConflict):
        review_collection(pg, first, 0, 'approved', 'Tester', 'Stale', {}, review_scope='all')
    payload['retrieved_at'] = '2026-10-19T00:00:00Z'
    second = store_collection(payload, tmp_path, pg)
    with pg() as db:
        assert read_collection(db, 'NEW1', second)['review'] is None
    withdrawn = review_collection(pg, first, review['id'], 'rejected', 'Tester', 'Withdraw', {})
    assert withdrawn['decision'] == 'rejected'
