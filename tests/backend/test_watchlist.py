"""UC6 trên dữ liệu giả định: không chọn/duyệt doanh nghiệp thật thay người dùng."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.api.app import create_app
from backend.api.service import ReportReader
from backend.collection.ssc import record_id
from backend.storage import watchlist
from backend.storage.models import DisclosureObservation
from backend.watchlist import compare_versions, calendar_events
from test_analytics import report
from test_dividend_history import pg, ledger, notice


def observation(tmp_path, *, status='complete', records=None, sections=None):
    sections = sections or [None]
    row = ['1', 'HOSE', 'SYN', 'Báo cáo tài chính Hợp nhất - Năm', 'Synthetic issuer', 'Kiểm toán 2025', '01/04/2026', '']
    record = {'cells': row, 'record_id': record_id({'cells': row}), 'section': None, 'ticker': 'SYN',
              'company_name': row[4], 'report_type': row[3], 'summary': row[5],
              'published_at': row[6], 'catalog_url': 'https://example.invalid/catalog'}
    records = [record] if records is None else records
    folder = tmp_path/'data/raw/ssc/watchlist/synthetic'; folder.mkdir(parents=True, exist_ok=True)
    html = folder/'catalog.html'; html.write_text('<p>Synthetic catalog</p>')
    ref = {'path': str(html.relative_to(tmp_path)), 'sha256': hashlib.sha256(html.read_bytes()).hexdigest()}
    payload = {'schema_version': 1, 'ticker': 'SYN', 'requested_sections': sections, 'status': status,
               'retrieved_at': '2026-10-25T00:00:00Z', 'records': records,
               'catalogs': [{'section': None, 'complete': True, 'record_count': len(records),
                             'pages_visited': 1, 'expected_pages': 1, 'snapshots': [ref]}],
               'errors': [] if status == 'complete' else [{'section': 'Other', 'reason': 'timeout'}]}
    raw = folder/'catalog.json'; raw.write_text(json.dumps(payload))
    return {**payload, 'source': {'path': str(raw.relative_to(tmp_path)), 'sha256': hashlib.sha256(raw.read_bytes()).hexdigest()}}


def saved(payload, identifier=1):
    return SimpleNamespace(id=identifier, payload=payload)


def test_watch_add_is_idempotent_and_removal_keeps_observations(pg, tmp_path):
    watchlist.add_company(pg, ' syn ', 'Synthetic issuer')
    first = watchlist.require_company(pg, 'SYN')
    watchlist.add_company(pg, 'SYN', 'Synthetic issuer renamed')
    assert watchlist.require_company(pg, 'SYN') == first
    identifier = watchlist.store_observation(pg, tmp_path, observation(tmp_path))
    watchlist.remove_company(pg, 'SYN')
    with pg() as db:
        assert db.get(DisclosureObservation, identifier) is not None
    with pytest.raises(LookupError): watchlist.require_company(pg, 'SYN')
    watchlist.remove_company(pg, 'SYN')


@pytest.mark.parametrize('change', ['raw', 'snapshot', 'coverage', 'ticker', 'duplicate', 'status', 'label'])
def test_store_observation_rejects_tampered_or_inconsistent_source(pg, tmp_path, change):
    watchlist.add_company(pg, 'SYN', 'Synthetic issuer')
    payload = observation(tmp_path)
    if change == 'raw':
        payload['retrieved_at'] = '2020-01-01'
    elif change == 'snapshot':
        (tmp_path/payload['catalogs'][0]['snapshots'][0]['path']).write_text('tampered')
    else:
        if change == 'coverage': payload['catalogs'][0]['pages_visited'] = 2
        elif change == 'ticker': payload['records'][0]['ticker'] = 'OTHER'
        elif change == 'duplicate': payload['records'].append(deepcopy(payload['records'][0])); payload['catalogs'][0]['record_count'] = 2
        elif change == 'status': payload['status'] = 'incomplete'
        elif change == 'label': payload['records'][0]['summary'] = 'Wrong parser mapping'
        raw = tmp_path/payload['source']['path']
        raw.write_text(json.dumps({k:v for k,v in payload.items() if k != 'source'}))
        payload['source']['sha256'] = hashlib.sha256(raw.read_bytes()).hexdigest()
    with pytest.raises(ValueError): watchlist.store_observation(pg, tmp_path, payload)
    with pg() as db:
        assert db.scalars(select(DisclosureObservation)).all() == []


def test_catalog_baseline_added_removed_and_failed_attempts_keep_previous_complete(tmp_path):
    first = observation(tmp_path)
    original = deepcopy(first)
    baseline = watchlist.disclosure_view([saved(first)])
    assert baseline['baseline'] and baseline['new_count'] == 0
    second = deepcopy(first)
    second['retrieved_at'] = '2026-10-26T00:00:00Z'
    second['records'][0]['record_id'] = 'b'*64
    view = watchlist.disclosure_view([saved(second, 2), saved(first)])
    assert not view['baseline'] and view['new_count'] == view['not_seen_count'] == 1
    failure = observation(tmp_path, status='incomplete', sections=[None, 'Other'])
    view = watchlist.disclosure_view([saved(failure, 3), saved(second, 2), saved(first)])
    assert view['status'] == 'incomplete' and view['observation_id'] == 2 and view['new_count'] == 1
    assert first == original
    assert watchlist.disclosure_view([])['status'] == 'not_collected'
    other_scope = deepcopy(second); other_scope['requested_sections'] = ['Other']
    assert watchlist.disclosure_view([saved(other_scope, 4), saved(first)])['baseline']


def ssc_report(run=1, **kwargs):
    value = report(run=run, **kwargs)
    value['source']['context_status'] = 'verified_ssc_form'
    return value


def test_version_diff_is_exact_and_pending_values_do_not_inherit_approval():
    old = ssc_report(cfo='120000000000000000000000000000')
    new = ssc_report(run=2, cfo='125000000000000000000000000000')
    before = deepcopy([old, new])
    result = compare_versions(old, new)
    cfo = next(r for r in result['rows'] if r['code'] == 'cfo')
    assert cfo['delta']['value'] == '5000000000000000000000000000'
    new['metrics'][1]['review_status'] = 'pending_review'
    approved = compare_versions(old, new)
    row = next(r for r in approved['rows'] if r['code'] == 'cfo')
    assert row['after']['value'] is None and row['after']['reason'] == 'not_approved'
    assert row['delta']['value'] is None
    assert compare_versions(old, new, 'preview')['rows'][1]['delta']['value'] == cfo['delta']['value']
    assert old == before[0]
    for key, value in [('ticker','OTHER'), ('fiscal_year',2024), ('scope','separate')]:
        changed = deepcopy(new); changed[key] = value
        with pytest.raises(ValueError): compare_versions(old, changed)
    with pytest.raises(ValueError): compare_versions(old, old)
    new['source']['context_status'] = 'verified_pdf_statements'
    with pytest.raises(ValueError): compare_versions(old, new)


def test_calendar_uses_source_dates_keeps_cafef_and_does_not_turn_record_date_into_meeting_date():
    cash = notice(); cash.update(scheduled_payment_date='2026-07-15', ex_date='2026-06-18',
        ex_date_source={'provider':'cafef', 'url':'https://example.invalid/cafef', 'sha256':'b'*64})
    meeting = notice('meeting'); meeting.update(kind='shareholder_meeting', components=[])
    entry = ledger([cash, meeting])
    original = deepcopy(entry)
    rows = calendar_events(entry)
    assert len(rows) == 4
    ex = next(e for e in rows if e['kind'] == 'ex_date')
    assert ex['source']['provider'] == 'cafef'
    assert next(e for e in rows if e['notice_id']=='meeting')['meeting_record_only']
    assert all(e['review_status'] == 'pending_review' for e in rows)
    assert not any(e['kind'] in {'meeting_date','confirmed_paid_at'} for e in rows)
    assert calendar_events(None) == [] and entry == original


def test_watch_api_requires_real_company_context_preserves_empty_list_and_source_hash(pg, tmp_path):
    reader = ReportReader(pg, tmp_path)
    registry = tmp_path/'registry.json'; registry.write_text(json.dumps({'sources': {'SYN': {'legal_name': 'Synthetic issuer'}}}))
    with TestClient(create_app(SimpleNamespace(source_registry=registry), reader)) as client:
        initial = client.get('/api/watchlist').json()
        assert initial == {'companies': [], 'events': [], 'reports': []}
        response = client.post('/api/watchlist', json={'ticker':'syn'})
        assert response.status_code == 201 and response.json()['ticker'] == 'SYN'
        assert client.post('/api/watchlist',json={'ticker':'SYN;drop'}).status_code == 422
        payload = observation(tmp_path)
        identifier = watchlist.store_observation(pg, tmp_path, payload)
        shown = client.get('/api/watchlist').json()
        assert shown['companies'][0]['disclosures']['observation_id'] == identifier
        url = f'/api/watchlist/SYN/observations/{identifier}/source'
        assert client.get(url).status_code == 200
        assert client.get(f'/api/watchlist/OTHER/observations/{identifier}/source').status_code == 404
        assert client.delete('/api/watchlist/SYN').status_code == 200
        assert client.get('/api/watchlist').json()['companies'] == []
        assert client.get(url).status_code == 200


def test_two_investors_keep_separate_watchlists_and_cannot_remove_each_others_company(pg, tmp_path):
    reader = ReportReader(pg, tmp_path)
    registry = tmp_path/'registry.json'
    registry.write_text(json.dumps({'sources': {'SYN': {'legal_name': 'Synthetic issuer'}}}))
    app = create_app(SimpleNamespace(source_registry=registry), reader)
    with TestClient(app) as first, TestClient(app) as second:
        first_login = first.post('/api/auth/login', json={
            'username': 'test-investor-a', 'password': 'test-investor-password-long-a'})
        second_login = second.post('/api/auth/login', json={
            'username': 'test-investor-b', 'password': 'test-investor-password-long-b'})
        first._test_csrf_token = first_login.json()['csrf_token']
        second._test_csrf_token = second_login.json()['csrf_token']
        assert first_login.status_code == second_login.status_code == 200
        assert first.post('/api/watchlist', json={'ticker': 'SYN'}).status_code == 201
        assert second.get('/api/watchlist').json()['companies'] == []
        assert second.post('/api/watchlist', json={'ticker': 'SYN'}).status_code == 201
        assert len(first.get('/api/watchlist').json()['companies']) == 1
        assert len(second.get('/api/watchlist').json()['companies']) == 1
        assert first.delete('/api/watchlist/SYN').status_code == 200
        assert first.get('/api/watchlist').json()['companies'] == []
        assert [row['ticker'] for row in second.get('/api/watchlist').json()['companies']] == ['SYN']


@pytest.mark.parametrize('status', ['complete', 'incomplete'])
def test_refresh_job_requires_selected_company_and_runs_only_catalog_stage(pg, tmp_path, monkeypatch, status):
    from backend.api.jobs import JobRunner
    import subprocess
    import sys
    settings = SimpleNamespace(workspace=tmp_path, inference_python=Path(sys.executable))
    runner = JobRunner(settings, tmp_path/'profile.json', pg)
    monkeypatch.setattr(runner.executor, 'submit', lambda *args: None)
    calls = []
    def execute(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, json.dumps({'status': status, 'observation_id':1}), '')
    monkeypatch.setattr(subprocess, 'run', execute)
    try:
        with pytest.raises(LookupError): runner.start('refresh-watch', ticker='SYN')
        watchlist.add_company(pg, 'SYN', 'Synthetic issuer')
        job = runner.start('refresh-watch', ticker='syn')
        with pytest.raises(RuntimeError): runner.start('refresh-watch', ticker='SYN')
        runner.execute(job, None)
        finished = runner.get(job['id'])
        assert finished['status'] == 'completed' and finished['result']['status'] == status
        assert len(calls) == 1 and 'collect-watch' in calls[0]
        assert not any(stage in calls[0] for stage in ['process-pdf', 'process-ssc', 'detect', 'recognize', 'store'])
        if status == 'incomplete': assert 'Giữ mốc' in finished['message']
        assert runner.active is None
    finally:
        runner.close()
