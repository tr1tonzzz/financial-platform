"""Tests exercise the canonical src package, including before editable installation."""
from pathlib import Path
import sys
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))


def pytest_configure(config):
    config.addinivalue_line('markers', 'raw_auth: exercise the authentication boundary without test-client auto-login')


import pytest


@pytest.fixture(autouse=True)
def authenticated_api_clients(monkeypatch, request):
    """Give existing API behavior tests an operator session; auth tests opt out explicitly."""
    from fastapi.testclient import TestClient

    accounts = [
        {'username': 'test-operator', 'password': 'test-operator-password-long', 'role': 'operator'},
        {'username': 'test-investor-a', 'password': 'test-investor-password-long-a', 'role': 'investor'},
        {'username': 'test-investor-b', 'password': 'test-investor-password-long-b', 'role': 'investor'},
    ]
    monkeypatch.setenv('FDP_AUTH_USERS', json.dumps(accounts))
    monkeypatch.setenv('FDP_AUTH_SESSION_SECRET', 'test-only-session-secret-with-sufficient-length-0001')

    if request.node.get_closest_marker('raw_auth'):
        return

    original_enter = TestClient.__enter__
    original_request = TestClient.request
    enabled = True

    def enter(client):
        original_enter(client)
        if enabled:
            response = original_request(client, 'POST', '/api/auth/login', json={
                'username': accounts[0]['username'], 'password': accounts[0]['password']})
            if response.status_code != 200:
                raise AssertionError(f'Test operator login failed: {response.status_code}')
            client._test_csrf_token = response.json()['csrf_token']
        return client

    def api_request(client, method, url, **kwargs):
        if enabled and method.upper() not in {'GET', 'HEAD', 'OPTIONS'}:
            headers = dict(kwargs.get('headers') or {})
            headers.setdefault('x-csrf-token', getattr(client, '_test_csrf_token', ''))
            kwargs['headers'] = headers
        return original_request(client, method, url, **kwargs)

    monkeypatch.setattr(TestClient, '__enter__', enter)
    monkeypatch.setattr(TestClient, 'request', api_request)
