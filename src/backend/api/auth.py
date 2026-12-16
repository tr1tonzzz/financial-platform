"""Environment-provisioned accounts and signed, short-lived browser sessions."""
from __future__ import annotations

import base64
import hmac
import json
import os
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path

COOKIE_NAME = 'fdp_session'
SESSION_SECONDS = 8 * 60 * 60


def load_auth_environment(workspace):
    """Load the ignored runtime account file before starting API or CLI processes."""
    from dotenv import load_dotenv

    return load_dotenv(Path(workspace) / 'runtime/auth.env', override=False)


@dataclass(frozen=True)
class Account:
    username: str
    password: str
    role: str
    password_hash: str | None = None

    @property
    def credential_material(self):
        return self.password_hash or self.password


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b'=').decode('ascii')


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))


class AttemptLimiter:
    """Đếm số lần thử trong một cửa sổ thời gian; mục hết hạn bị dọn để bộ nhớ không tăng mãi."""
    def __init__(self, limit, window_seconds, clock=None):
        self.limit, self.window = limit, window_seconds
        self.clock = clock or (lambda: time.time())
        self.attempts = {}

    def _prune(self, now):
        for key in [k for k, (_, started) in self.attempts.items() if now - started >= self.window]:
            del self.attempts[key]

    def allowed(self, key):
        self._prune(self.clock())
        count, _ = self.attempts.get(key, (0, None))
        return count < self.limit

    def record(self, key):
        now = self.clock()
        self._prune(now)
        count, started = self.attempts.get(key, (0, now))
        self.attempts[key] = (count + 1, started)

    def clear(self, key):
        self.attempts.pop(key, None)


class AuthConfig:
    """Environment accounts plus live DB credentials; only password hashes are persisted."""
    def __init__(self, environ=None):
        env = os.environ if environ is None else environ
        self.secret = env.get('FDP_AUTH_SESSION_SECRET', '')
        try:
            self.minimum_password_length = int(env.get('FDP_AUTH_MIN_PASSWORD_LENGTH', '12'))
            self.password_policy_valid = 1 <= self.minimum_password_length <= 128
        except (TypeError, ValueError):
            self.minimum_password_length = 12
            self.password_policy_valid = False
        self.accounts = {}
        self.sessions = None
        self.revoked_sessions = set()
        # Giới hạn theo địa chỉ gửi yêu cầu, trong bộ nhớ của tiến trình API.
        self.login_failures = AttemptLimiter(limit=10, window_seconds=900)
        self.registrations = AttemptLimiter(limit=5, window_seconds=3600)
        raw_accounts = env.get('FDP_AUTH_USERS')
        if raw_accounts:
            try:
                for row in json.loads(raw_accounts):
                    username, password, role = row['username'], row['password'], row['role']
                    if (isinstance(username, str) and isinstance(password, str) and
                            isinstance(role, str) and username.strip() and role in {'operator', 'investor'}):
                        username = username.strip()
                        key = username.casefold()
                        if key in self.accounts:
                            self.accounts.clear()
                            break
                        self.accounts[key] = Account(username, password, role)
            except (ValueError, TypeError, KeyError, AttributeError):
                self.accounts.clear()
        else:
            for role in ('operator', 'investor'):
                username = env.get(f'FDP_{role.upper()}_USERNAME', '').strip()
                password = env.get(f'FDP_{role.upper()}_PASSWORD', '')
                if username and password:
                    self.accounts[username.casefold()] = Account(username, password, role)

    @property
    def ready(self):
        role_counts = {role: sum(account.role == role for account in self.accounts.values())
                       for role in ('operator', 'investor')}
        passwords_ready = all(account.password_hash is not None or
                              len(account.password) >= self.minimum_password_length
                              for account in self.accounts.values())
        usernames_ready = all(1 <= len(account.username) <= 120 for account in self.accounts.values())
        return (len(self.secret.encode('utf-8')) >= 32 and
                role_counts['operator'] >= 1 and role_counts['investor'] >= 1
                and self.password_policy_valid and passwords_ready and usernames_ready)

    def authenticate(self, username, password):
        from backend.storage.accounts import verify_password

        account = self.find_account(username)
        # Compare even when the account does not exist to reduce username timing leakage.
        if account is None:
            hmac.compare_digest(secrets.token_urlsafe(24).encode(), password.encode())
            return None
        valid = (verify_password(password, account.password_hash) if account.password_hash else
                 hmac.compare_digest(account.password.encode(), password.encode()))
        if not valid:
            return None
        return account

    def load_registered_accounts(self, sessions):
        # Read credentials on demand so other workers see signups, changes and deletions.
        self.sessions = sessions

    def find_account(self, username):
        key = username.strip().casefold()
        if key in self.accounts:
            return self.accounts[key]
        if self.sessions is not None:
            from backend.storage.models import UserAccount
            with self.sessions() as db:
                row = db.get(UserAccount, key)
                if row is not None and row.role == 'investor':
                    return Account(row.username, '', row.role, row.password_hash)
        return None

    def issue(self, account):
        now = int(time.time())
        payload = {'sub': account.username, 'role': account.role, 'iat': now,
                   'exp': now + SESSION_SECONDS, 'csrf': secrets.token_urlsafe(24),
                   'sid': secrets.token_urlsafe(24),
                   'credential': hmac.digest(self.secret.encode(), account.credential_material.encode(), 'sha256').hex()}
        encoded = _b64(json.dumps(payload, separators=(',', ':'), sort_keys=True).encode())
        signature = _b64(hmac.digest(self.secret.encode(), encoded.encode(), 'sha256'))
        return f'{encoded}.{signature}', payload

    def decode(self, token):
        if not self.ready or not token or '.' not in token:
            return None
        encoded, signature = token.split('.', 1)
        expected = _b64(hmac.digest(self.secret.encode(), encoded.encode(), 'sha256'))
        if not hmac.compare_digest(signature.encode('utf-8'), expected.encode('ascii')):
            return None
        try:
            payload = json.loads(_unb64(encoded))
            account = self.find_account(str(payload['sub']))
            if (account is None or account.role != payload['role'] or
                    type(payload['exp']) is not int or payload['exp'] <= int(time.time()) or
                    not isinstance(payload.get('sid'), str) or not payload['sid'] or
                    payload.get('sid') in self.revoked_sessions or
                    not hmac.compare_digest(payload.get('credential', ''),
                                            hmac.digest(self.secret.encode(), account.credential_material.encode(), 'sha256').hex()) or
                    not isinstance(payload.get('csrf'), str)):
                return None
            if self.sessions is not None:
                from backend.storage.models import RevokedSession
                with self.sessions() as db:
                    if db.get(RevokedSession, payload['sid']) is not None:
                        return None
            return {'username': account.username, 'role': account.role,
                    'csrf': payload['csrf'], 'expires_at': payload['exp'], 'sid': payload['sid']}
        except (ValueError, TypeError, KeyError, json.JSONDecodeError):
            return None

    def revoke(self, identity):
        if self.sessions is not None:
            from datetime import datetime, timezone
            from sqlalchemy import delete
            from sqlalchemy.dialects.postgresql import insert
            from backend.storage.models import RevokedSession

            # Commit before confirming logout; all workers and restarts honor revocation.
            with self.sessions.begin() as db:
                db.execute(delete(RevokedSession).where(RevokedSession.expires_at <= datetime.now(timezone.utc)))
                db.execute(insert(RevokedSession).values(
                    session_id=identity['sid'],
                    expires_at=datetime.fromtimestamp(identity['expires_at'], timezone.utc),
                ).on_conflict_do_nothing())
            return
        self.revoked_sessions.add(identity['sid'])


# Explicit method/route contracts: adding a new API must also assign its roles.
# Financial source data is shared; personal records are additionally owner-filtered in routes.
PUBLIC_ROUTES = {
    ('POST', '/api/auth/login'), ('POST', '/api/auth/register'), ('GET', '/api/auth/session'),
}
SHARED_ROUTES = {
    ('POST', '/api/auth/logout'),
    ('GET', '/api/collection-options'), ('GET', '/api/comparison-groups'),
    ('GET', '/api/companies/search'), ('POST', '/api/analytics'),
    ('GET', '/api/reports'), ('GET', '/api/reports/{run_id}'),
    ('GET', '/api/reports/{run_id}/export.csv'), ('GET', '/api/reports/{run_id}/source'),
    ('GET', '/api/dividends/{ticker}'), ('GET', '/api/dividend-collections'),
    ('GET', '/api/dividend-collections/{collection_id}'),
    ('GET', '/api/dividend-collections/{collection_id}/sources/{sha256}'),
    ('GET', '/api/dividend-analyses'), ('POST', '/api/dividend-analyses'),
    ('GET', '/api/dividend-analyses/{analysis_id}'), ('DELETE', '/api/dividend-analyses/{analysis_id}'),
    ('POST', '/api/cash-scenarios'),
    ('GET', '/api/analyses'), ('POST', '/api/analyses'),
    ('GET', '/api/analyses/{analysis_id}'), ('DELETE', '/api/analyses/{analysis_id}'),
    ('GET', '/api/watchlist'), ('POST', '/api/watchlist'), ('DELETE', '/api/watchlist/{ticker}'),
    ('GET', '/api/watchlist/{ticker}/observations/{observation_id}/source'),
    ('GET', '/api/report-comparison'),
}
OPERATOR_ROUTES = {
    ('GET', '/api/industry-catalog'), ('POST', '/api/industry-catalog'),
    ('GET', '/api/audit-events'),
    ('POST', '/api/jobs'), ('POST', '/api/jobs/pdf'), ('GET', '/api/jobs/{job_id}'), ('GET', '/api/data-issues'),
    ('POST', '/api/candidates/{candidate_id}/reviews'),
    ('POST', '/api/reports/{run_id}/metric-reviews'), ('POST', '/api/reports/{run_id}/reviews'),
    ('DELETE', '/api/reports/{run_id}'),
    ('POST', '/api/dividend-collections/{collection_id}/reviews'), ('POST', '/api/dividend-collections/{collection_id}/pdf-link'),
    ('POST', '/api/dividend-collections/{collection_id}/review-plan'),
}


def _route_pattern(path):
    return re.compile(''.join('[^/]+' if part.startswith('{') else re.escape(part)
                              for part in re.split(r'(\{[^}]+\})', path)))


_POLICY = [(method, _route_pattern(path), roles)
           for routes, roles in ((SHARED_ROUTES, {'operator', 'investor'}),
                                 (OPERATOR_ROUTES, {'operator'}))
           for method, path in routes]


def permitted(role, method, path):
    """Deny unclassified routes, including GET; frontend visibility is not authorization."""
    return any(role in roles and method == allowed_method and pattern.fullmatch(path)
               for allowed_method, pattern, roles in _POLICY)
