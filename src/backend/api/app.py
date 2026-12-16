"""Tạo ứng dụng FastAPI với cấu hình rõ ràng, lịch sử duyệt và tác vụ xử lý; không đọc/ghi hay kết nối khi import.

Route nằm trong backend.api.routes theo từng nhóm nghiệp vụ; file này chỉ lo vòng đời tài nguyên,
kiểm tra đăng nhập/CSRF và cách đổi lỗi chung thành phản hồi HTTP.
"""
import argparse
from contextlib import asynccontextmanager
import hmac
import logging
import json
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from sqlalchemy.exc import SQLAlchemyError
from .jobs import JobRunner
from backend.settings import load_settings
from backend.storage.database import Database
from .service import ReportReader
from .auth import AuthConfig, COOKIE_NAME, PUBLIC_ROUTES, permitted
from .routes import analytics, auth as auth_routes, catalog, dividends, operations, reports, watchlist


def create_app(settings, reader=None, profile=None):
    from backend.company_catalog import comparison_groups
    registry_path = getattr(settings, 'source_registry', None)
    registry = json.loads(registry_path.read_text(encoding='utf-8')) if registry_path is not None else {}
    groups = comparison_groups(registry) if registry_path is not None else getattr(reader, 'comparison_groups', [])
    # Mở database và runner khi API bắt đầu, đóng executor và pool kết nối khi API dừng.
    @asynccontextmanager
    async def lifespan(app):
        database = None
        jobs = None
        try:
            if reader is None:
                database = Database.from_env_file(settings.database_env)
                app.state.reader = ReportReader(database.sessions, settings.workspace, groups)
            else:
                app.state.reader = reader
            sessions = getattr(app.state.reader, 'sessions', None)
            if sessions is not None:
                auth.load_registered_accounts(sessions)
            if profile is not None:
                jobs = JobRunner(settings, profile, app.state.reader.sessions)
            app.state.jobs = jobs
            yield
        finally:
            if jobs is not None:
                jobs.close()
            if database is not None:
                database.engine.dispose()

    app = FastAPI(title='Financial Data Platform', version='0.1.0', lifespan=lifespan)
    auth = AuthConfig()
    app.state.auth = auth

    @app.middleware('http')
    async def authenticate_api(request: Request, call_next):
        path = request.url.path
        if not (path == '/api' or path.startswith('/api/')) or (request.method, path) in PUBLIC_ROUTES:
            return await call_next(request)
        if not auth.ready:
            return JSONResponse(status_code=503, content={'detail':
                'Đăng nhập chưa được cấu hình. Thiết lập tài khoản operator, investor và khóa phiên FDP_AUTH_SESSION_SECRET.'})
        try:
            identity = await run_in_threadpool(auth.decode, request.cookies.get(COOKIE_NAME))
        except SQLAlchemyError:
            # Middleware runs outside route exception handlers: fail closed on DB failure.
            return JSONResponse(status_code=503, content={'detail': 'Chưa thể kiểm tra phiên đăng nhập.'})
        if identity is None:
            return JSONResponse(status_code=401, content={'detail': 'Vui lòng đăng nhập để tiếp tục.'})
        request.state.identity = identity
        if not permitted(identity['role'], request.method, path):
            return JSONResponse(status_code=403, content={'detail': 'Vai trò hiện tại không được phép thực hiện thao tác này.'})
        if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            csrf = request.headers.get('x-csrf-token', '')
            if not hmac.compare_digest(csrf.encode('utf-8'), identity['csrf'].encode('utf-8')):
                return JSONResponse(status_code=403, content={'detail': 'Phiên bảo mật không hợp lệ; tải lại trang rồi thử lại.'})
        return await call_next(request)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, error: SQLAlchemyError):
        # Không đưa URL kết nối hoặc thông tin đăng nhập vào phản hồi trình duyệt hay log.
        logging.getLogger(__name__).error('Database read failed: %s', type(error).__name__)
        return JSONResponse(status_code=503, content={'detail': 'Không đọc được PostgreSQL. Kiểm tra dịch vụ database và cấu hình kết nối.'})

    @app.exception_handler(LookupError)
    async def not_found(request: Request, error: LookupError):
        return JSONResponse(status_code=404, content={'detail': str(error)})

    auth_routes.register_routes(app, auth)
    catalog.register_routes(app, settings, registry, groups)
    operations.register_routes(app)
    reports.register_routes(app)
    analytics.register_routes(app)
    dividends.register_routes(app)
    watchlist.register_routes(app, settings)
    return app


# Khởi động API cục bộ từ cấu hình chỉ định, tách khỏi CLI chạy toàn pipeline.
def main():
    import uvicorn
    parser = argparse.ArgumentParser(description='Financial data management and exploration API')
    parser.add_argument('--config', required=True)
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    settings = load_settings(args.config)
    from .auth import load_auth_environment
    load_auth_environment(settings.workspace)
    uvicorn.run(create_app(settings, profile=args.config), host='127.0.0.1', port=args.port)


if __name__ == '__main__':
    main()
