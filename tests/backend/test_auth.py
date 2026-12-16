"""Authentication boundary and role checks that do not need a database."""
import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.auth import AuthConfig, permitted


pytestmark = pytest.mark.raw_auth


def test_auth_config_supports_multiple_accounts_per_role(monkeypatch):
    monkeypatch.setenv('FDP_AUTH_USERS', '[{"username":"operator","password":"operator-password-long","role":"operator"},'
                      '{"username":"investor-a","password":"investor-password-long-a","role":"investor"},'
                      '{"username":"investor-b","password":"investor-password-long-b","role":"investor"}]')
    monkeypatch.setenv('FDP_AUTH_SESSION_SECRET', 'a-session-secret-with-at-least-thirty-two-bytes')
    auth = AuthConfig()
    assert auth.ready
    assert auth.authenticate('INVESTOR-B', 'investor-password-long-b').username == 'investor-b'
    assert auth.authenticate('investor-b', 'wrong-password') is None


def test_short_password_requires_explicit_runtime_policy_override(monkeypatch):
    monkeypatch.setenv('FDP_AUTH_USERS', '[{"username":"operator","password":"123","role":"operator"},'
                      '{"username":"investor","password":"123","role":"investor"}]')
    monkeypatch.setenv('FDP_AUTH_SESSION_SECRET', 'a-session-secret-with-at-least-thirty-two-bytes')
    monkeypatch.delenv('FDP_AUTH_MIN_PASSWORD_LENGTH', raising=False)
    assert not AuthConfig().ready
    monkeypatch.setenv('FDP_AUTH_MIN_PASSWORD_LENGTH', '3')
    assert AuthConfig().ready


def test_login_session_role_boundary_csrf_and_logout(monkeypatch):
    monkeypatch.setenv('FDP_AUTH_USERS', '[{"username":"operator","password":"operator-password-long","role":"operator"},'
                      '{"username":"investor-a","password":"investor-password-long-a","role":"investor"},'
                      '{"username":"investor-b","password":"investor-password-long-b","role":"investor"}]')
    monkeypatch.setenv('FDP_AUTH_SESSION_SECRET', 'a-session-secret-with-at-least-thirty-two-bytes')
    with TestClient(create_app(object(), object())) as client:
        assert client.get('/api/collection-options').status_code == 401
        failed = client.post('/api/auth/login', json={'username': 'investor-a', 'password': 'wrong-password'})
        assert failed.status_code == 401
        login = client.post('/api/auth/login', json={'username': 'investor-a', 'password': 'investor-password-long-a'})
        assert login.status_code == 200
        csrf = login.json()['csrf_token']
        assert client.get('/api/auth/session').json()['user'] == {'username': 'investor-a', 'role': 'investor'}
        assert client.get('/api/collection-options').status_code == 200
        assert client.post('/api/jobs', json={}).status_code == 403
        assert client.post('/api/watchlist', json={}).status_code == 403
        assert client.post('/api/watchlist', json={}, headers={'x-csrf-token': csrf}).status_code == 422
        logout = client.post('/api/auth/logout', headers={'x-csrf-token': csrf})
        assert logout.status_code == 200
        assert client.get('/api/collection-options').status_code == 401


def test_investor_can_save_personal_work_but_cannot_review_shared_data():
    assert permitted('investor', 'POST', '/api/dividend-analyses')
    assert permitted('investor', 'POST', '/api/watchlist')
    assert not permitted('investor', 'POST', '/api/reports/1/reviews')
    assert not permitted('investor', 'POST', '/api/jobs')
    assert permitted('operator', 'POST', '/api/reports/1/reviews')


def test_every_api_route_has_an_explicit_access_policy():
    from backend.api.auth import PUBLIC_ROUTES, SHARED_ROUTES, OPERATOR_ROUTES
    actual = {(method, route.path) for route in create_app(object(), object()).routes
              if route.path.startswith('/api/') for method in route.methods}
    assert actual == PUBLIC_ROUTES | SHARED_ROUTES | OPERATOR_ROUTES
    assert not (SHARED_ROUTES & OPERATOR_ROUTES)


@pytest.mark.parametrize('role', ['operator', 'investor', 'admin', '', None])
@pytest.mark.parametrize('method,path', [
    ('GET', '/api/new-admin-route'), ('POST', '/api/watchlist/SYN/admin'),
    ('DELETE', '/api/dividend-analyses/1/nested'), ('DELETE', '/api/watchlist'),
])
def test_unclassified_routes_are_denied_even_for_read_requests(role, method, path):
    assert not permitted(role, method, path)


def test_investor_cannot_call_any_operator_route_directly():
    import re
    from backend.api.auth import OPERATOR_ROUTES
    with TestClient(create_app(object(), object())) as client:
        login = client.post('/api/auth/login', json={
            'username': 'test-investor-a', 'password': 'test-investor-password-long-a'})
        for method, route in OPERATOR_ROUTES:
            path = re.sub(r'\{[^}]+\}', '1', route)
            response = client.request(method, path, json={},
                                      headers={'x-csrf-token': login.json()['csrf_token']})
            assert response.status_code == 403, (method, path, response.text)
            assert permitted('operator', method, path)


def test_session_tampering_expiry_role_change_and_logout(monkeypatch):
    from backend.api.auth import Account, SESSION_SECONDS
    auth = AuthConfig()
    account = auth.find_account('test-operator')
    token, payload = auth.issue(account)
    assert auth.decode(token)['role'] == 'operator'
    assert auth.decode(token + 'x') is None
    assert auth.decode(token.split('.')[0] + '.é') is None
    assert auth.decode('malformed') is None
    with monkeypatch.context() as clock:
        clock.setattr('backend.api.auth.time.time', lambda: payload['iat'] + SESSION_SECONDS)
        assert auth.decode(token) is None
    auth.accounts[account.username] = Account(account.username, account.password, 'investor')
    assert auth.decode(token) is None
    auth.accounts[account.username] = account
    auth.revoke(auth.decode(token))
    assert auth.decode(token) is None


def test_csrf_token_from_another_session_cannot_authorize_write(monkeypatch):
    import backend.api.routes.reports as module
    calls = []
    monkeypatch.setattr(module, 'review_candidate', lambda *args, **kwargs: calls.append(kwargs) or kwargs)
    app = create_app(object(), type('Reader', (), {'sessions': None})())
    with TestClient(app) as client:
        first = client.post('/api/auth/login', json={
            'username': 'test-operator', 'password': 'test-operator-password-long'})
        second = client.post('/api/auth/login', json={
            'username': 'test-operator', 'password': 'test-operator-password-long'})
        payload = {'reviewer': 'forged-operator', 'decision': 'approved',
                   'reason': 'Synthetic review', 'expected_revision': 0}
        assert client.post('/api/candidates/1/reviews', json=payload,
                           headers={'x-csrf-token': first.json()['csrf_token']}).status_code == 403
        assert not calls
        response = client.post('/api/candidates/1/reviews', json=payload,
                               headers={'x-csrf-token': second.json()['csrf_token']})
        assert response.status_code == 201
        assert calls[0]['reviewer'] == 'test-operator'


def test_attempt_limiter_blocks_within_window_and_forgets_expired_entries():
    from backend.api.auth import AttemptLimiter
    now = [1000.0]
    limiter = AttemptLimiter(limit=2, window_seconds=60, clock=lambda: now[0])
    limiter.record('a')
    limiter.record('a')
    limiter.record('b')
    assert not limiter.allowed('a') and limiter.allowed('b')
    now[0] += 60
    # Hết cửa sổ: được thử lại và mục cũ bị xóa khỏi bộ nhớ.
    assert limiter.allowed('a') and limiter.attempts == {}
    limiter.record('a')
    limiter.clear('a')
    assert 'a' not in limiter.attempts


def test_registration_is_rate_limited_per_address(monkeypatch):
    app = create_app(object(), type('Reader', (), {'sessions': None})())
    with TestClient(app) as client:
        app.state.auth.registrations.limit = 1
        # Lần đầu bị từ chối vì mật khẩu ngắn; lần thử vẫn được đếm để chặn dò tên hoặc spam.
        assert client.post('/api/auth/register', json={'username': 'new-investor', 'password': 'x'}).status_code == 422
        blocked = client.post('/api/auth/register', json={'username': 'other-investor', 'password': 'x' * 20})
        assert blocked.status_code == 429
