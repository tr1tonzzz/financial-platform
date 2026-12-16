"""Create and read persistent investor accounts without storing clear-text passwords."""
from __future__ import annotations

import base64
import hashlib
import re
import secrets


from backend.storage.models import UserAccount

USERNAME_PATTERN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{2,31}$')
SCRYPT_N = 1 << 14
SCRYPT_R = 8
SCRYPT_P = 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode('utf-8'), salt=salt, n=SCRYPT_N,
                            r=SCRYPT_R, p=SCRYPT_P, dklen=64)
    return '$'.join(('scrypt', str(SCRYPT_N), str(SCRYPT_R), str(SCRYPT_P),
                     base64.urlsafe_b64encode(salt).decode('ascii'),
                     base64.urlsafe_b64encode(digest).decode('ascii')))


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, n, r, p, salt_text, digest_text = encoded.split('$')
        if algorithm != 'scrypt':
            return False
        salt = base64.urlsafe_b64decode(salt_text.encode('ascii'))
        expected = base64.urlsafe_b64decode(digest_text.encode('ascii'))
        actual = hashlib.scrypt(password.encode('utf-8'), salt=salt, n=int(n), r=int(r), p=int(p), dklen=len(expected))
        return secrets.compare_digest(actual, expected)
    except (ValueError, TypeError, MemoryError):
        return False


def register_investor(sessions, username: str, password: str, minimum_password_length: int):
    username = username.strip()
    if not USERNAME_PATTERN.fullmatch(username):
        raise ValueError('Tên đăng nhập cần 3–32 ký tự: chữ Latin, số, dấu chấm, gạch dưới hoặc gạch ngang.')
    if len(password) < minimum_password_length:
        raise ValueError(f'Mật khẩu cần ít nhất {minimum_password_length} ký tự.')
    normalized = username.casefold()
    password_hash = hash_password(password)
    with sessions.begin() as db:
        if db.get(UserAccount, normalized) is not None:
            raise ValueError('Tên đăng nhập đã được sử dụng.')
        db.add(UserAccount(username=normalized, password_hash=password_hash,
                           role='investor'))
    return normalized, password_hash

