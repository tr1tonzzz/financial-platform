"""Đăng nhập, đăng ký nhà đầu tư, đăng xuất và đọc phiên hiện tại."""
import logging
from fastapi import HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from backend.api.auth import Account, COOKIE_NAME, SESSION_SECONDS
from backend.api.schemas import LoginRequest, RegisterRequest


def _set_session_cookie(request, response, token):
    # Cookie chỉ gửi cho /api, không đọc được từ JavaScript và không gửi kèm request khác site.
    response.set_cookie(COOKIE_NAME, token, max_age=SESSION_SECONDS, httponly=True,
                        secure=request.url.scheme == 'https', samesite='strict', path='/api')


def register_routes(app, auth):
    @app.get('/api/auth/session')
    def auth_session(request: Request):
        identity = auth.decode(request.cookies.get(COOKIE_NAME)) if auth.ready else None
        return {'configured': auth.ready, 'user': ({'username': identity['username'], 'role': identity['role']}
                                                    if identity else None),
                'csrf_token': identity['csrf'] if identity else None}

    @app.post('/api/auth/login')
    def login(payload: LoginRequest, request: Request, response: Response):
        if not auth.ready:
            raise HTTPException(503, 'Đăng nhập chưa được cấu hình. Thiết lập hai tài khoản và khóa phiên trong môi trường chạy.')
        remote = request.client.host if request.client else 'unknown'
        if not auth.login_failures.allowed(remote):
            raise HTTPException(429, 'Đăng nhập tạm khóa do có quá nhiều lần thử sai. Thử lại sau 15 phút.')
        account = auth.authenticate(payload.username, payload.password)
        if account is None:
            auth.login_failures.record(remote)
            raise HTTPException(401, 'Tên đăng nhập hoặc mật khẩu không đúng.')
        auth.login_failures.clear(remote)
        token, identity = auth.issue(account)
        _set_session_cookie(request, response, token)
        return {'user': {'username': account.username, 'role': account.role}, 'csrf_token': identity['csrf']}

    @app.post('/api/auth/register', status_code=201)
    def register(payload: RegisterRequest, request: Request, response: Response):
        if not auth.ready:
            raise HTTPException(503, 'Đăng ký chưa sẵn sàng. Người vận hành cần cấu hình tài khoản và khóa phiên trước.')
        remote = request.client.host if request.client else 'unknown'
        if not auth.registrations.allowed(remote):
            raise HTTPException(429, 'Đã tạo quá nhiều tài khoản từ địa chỉ này. Thử lại sau 1 giờ.')
        # Đếm cả lần đăng ký lỗi để không dò tên đăng nhập hoặc tạo tài khoản rác liên tục.
        auth.registrations.record(remote)
        username = payload.username.strip()
        key = username.casefold()
        if auth.find_account(key) is not None:
            raise HTTPException(409, 'Tên đăng nhập đã được sử dụng.')
        try:
            from backend.storage.accounts import register_investor
            normalized, password_hash = register_investor(
                request.app.state.reader.sessions, username, payload.password,
                auth.minimum_password_length)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except IntegrityError as error:
            # Concurrent registrations can race after the availability check; keep the DB error private.
            logging.getLogger(__name__).warning('Investor registration conflict: %s', type(error).__name__)
            raise HTTPException(409, 'Tên đăng nhập đã được sử dụng.') from error
        except SQLAlchemyError as error:
            logging.getLogger(__name__).error('Investor registration failed: %s', type(error).__name__)
            raise HTTPException(503, 'Chưa thể tạo tài khoản lúc này.') from error
        # Tài khoản đăng ký đã lưu DB; phiên mới dùng hash vừa tạo, không giữ mật khẩu gốc.
        account = Account(normalized, '', 'investor', password_hash)
        token, identity = auth.issue(account)
        _set_session_cookie(request, response, token)
        return {'user': {'username': account.username, 'role': account.role}, 'csrf_token': identity['csrf']}

    @app.post('/api/auth/logout')
    def logout(request: Request, response: Response):
        auth.revoke(request.state.identity)
        response.delete_cookie(COOKIE_NAME, path='/api', httponly=True, samesite='strict')
        return {'ok': True}
