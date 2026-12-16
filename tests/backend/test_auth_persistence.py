"""Session and owner boundaries using synthetic rows in disposable PostgreSQL schemas."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.auth import COOKIE_NAME
from backend.storage.accounts import hash_password
from backend.storage.models import UserAccount, DividendAnalysis
from test_dividend_history import pg

pytestmark = pytest.mark.raw_auth


def test_registration_and_logout_are_visible_across_running_workers_and_restart(pg, tmp_path):
    reader = SimpleNamespace(sessions=pg, workspace=tmp_path)
    first = create_app(SimpleNamespace(), reader)
    second = create_app(SimpleNamespace(), reader)
    with TestClient(first) as a, TestClient(second) as b:
        signup = a.post('/api/auth/register', json={
            'username': 'registered-user', 'password': 'registered-password-long', 'role': 'operator'})
        assert signup.status_code == 201
        token = a.cookies.get(COOKIE_NAME)
        assert signup.json()['user']['role'] == 'investor'
        # The second worker was already running when registration committed.
        login = b.post('/api/auth/login', json={
            'username': 'registered-user', 'password': 'registered-password-long'})
        assert login.status_code == 200
        assert second.state.auth.decode(token) is not None
        assert a.post('/api/auth/logout', headers={'x-csrf-token': signup.json()['csrf_token']}).status_code == 200
        assert second.state.auth.decode(token) is None
        assert b.get('/api/auth/session').json()['user']['username'] == 'registered-user'
    with TestClient(create_app(SimpleNamespace(), reader)) as restarted:
        restarted.cookies.set(COOKIE_NAME, token)
        assert restarted.get('/api/collection-options').status_code == 401


def test_changed_or_deleted_database_credentials_invalidate_existing_sessions(pg, tmp_path):
    reader = SimpleNamespace(sessions=pg, workspace=tmp_path)
    with TestClient(create_app(SimpleNamespace(), reader)) as client:
        assert client.post('/api/auth/register', json={
            'username': 'mutable-user', 'password': 'original-password-long'}).status_code == 201
        with pg.begin() as db:
            db.get(UserAccount, 'mutable-user').password_hash = hash_password('replacement-password-long')
        assert client.get('/api/collection-options').status_code == 401
        assert client.post('/api/auth/login', json={
            'username': 'mutable-user', 'password': 'original-password-long'}).status_code == 401
        assert client.post('/api/auth/login', json={
            'username': 'mutable-user', 'password': 'replacement-password-long'}).status_code == 200
        with pg.begin() as db:
            db.delete(db.get(UserAccount, 'mutable-user'))
        assert client.get('/api/collection-options').status_code == 401


@pytest.mark.parametrize('other', ['test-investor-b', 'test-operator'])
def test_saved_analysis_cannot_be_listed_read_exported_or_deleted_by_another_account(pg, tmp_path, other):
    with pg.begin() as db:
        row = DividendAnalysis(owner_username='test-investor-a', snapshot_id='a' * 64,
                               payload={'ticker': 'SYN'}, note='Synthetic private note')
        db.add(row)
        db.flush()
        identifier = row.id
    reader = SimpleNamespace(sessions=pg, workspace=tmp_path)
    with TestClient(create_app(SimpleNamespace(), reader)) as client:
        password = 'test-operator-password-long' if other == 'test-operator' else 'test-investor-password-long-b'
        login = client.post('/api/auth/login', json={'username': other, 'password': password})
        assert client.get('/api/dividend-analyses?ticker=SYN').json()['analyses'] == []
        for suffix in ['', '?download=true']:
            assert client.get(f'/api/dividend-analyses/{identifier}{suffix}').status_code == 404
        assert client.request('DELETE', f'/api/dividend-analyses/{identifier}',
                              json={'expected_snapshot': 'a' * 64},
                              headers={'x-csrf-token': login.json()['csrf_token']}).status_code == 404
    with pg() as db:
        assert db.get(DividendAnalysis, identifier).note == 'Synthetic private note'
