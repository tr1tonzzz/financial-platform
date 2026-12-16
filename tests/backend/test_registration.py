"""Self-registration persists investor accounts and never grants operator role."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.storage.models import UserAccount
from test_dividend_history import pg


def test_registration_creates_persistent_investor_and_never_operator(pg, tmp_path):
    class Reader:
        sessions = pg
        workspace = tmp_path

    app = create_app(SimpleNamespace(), Reader())
    with TestClient(app) as client:
        created = client.post('/api/auth/register', json={
            'username': 'new-investor',
            'password': 'registration-password-long',
            'role': 'operator',
        })
        assert created.status_code == 201
        assert created.json()['user'] == {'username': 'new-investor', 'role': 'investor'}
        assert client.get('/api/auth/session').json()['user']['role'] == 'investor'
        client._test_csrf_token = created.json()['csrf_token']
        assert client.post('/api/jobs', json={}).status_code == 403
        assert client.post('/api/auth/register', json={
            'username': 'new-investor', 'password': 'another-password-long'}).status_code == 409
        with pg() as db:
            stored = db.get(UserAccount, 'new-investor')
            assert stored.role == 'investor'
            assert stored.password_hash != 'registration-password-long'

    # A fresh app instance reloads the account from the database, not process memory.
    with TestClient(create_app(SimpleNamespace(), Reader())) as client:
        login = client.post('/api/auth/login', json={
            'username': 'new-investor', 'password': 'registration-password-long'})
        assert login.status_code == 200
        assert client.get('/api/auth/session').json()['user'] == {
            'username': 'new-investor', 'role': 'investor'}
