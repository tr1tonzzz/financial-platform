"""Chạy công việc pipeline, nhận PDF tải lên, theo dõi lỗi dữ liệu và nhật ký kiểm toán."""
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from fastapi import HTTPException, Query, Request
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from backend.api.schemas import JobRequest


def _runner(request, message='Chưa cấu hình công việc pipeline.'):
    runner = request.app.state.jobs
    if runner is None:
        raise HTTPException(503, message)
    return runner


def register_routes(app):
    @app.post('/api/jobs', status_code=202)
    def start_job(request: Request, payload: JobRequest):
        runner = _runner(request, 'Chưa cấu hình lệnh pipeline cho dịch vụ web.')
        try:
            return runner.start(**payload.model_dump())
        except (ValueError, RuntimeError) as error:
            raise HTTPException(409 if isinstance(error, RuntimeError) else 422, str(error)) from error

    @app.post('/api/jobs/pdf', status_code=202)
    async def upload_pdf(request: Request, ticker: str, year: int, filename: str = Query(max_length=255),
                         legal_name: str | None = Query(default=None, max_length=250),
                         kind: Literal['financial', 'notice', 'resolution'] = 'financial',
                         published: str | None = None, target_notice_id: str | None = Query(default=None, max_length=120)):
        from backend.collection.models import CollectionError, ReportTarget
        from backend.collection.pdf import MAX_MANUAL_PDF_BYTES
        runner = _runner(request)
        if request.headers.get('content-type', '').partition(';')[0].lower() != 'application/pdf':
            raise HTTPException(415, 'Cần gửi tệp PDF.')
        # Tên tệp chỉ dùng trong thư mục tạm; chặn đường dẫn để không ghi ra ngoài thư mục đó.
        if (not filename or filename in {'.', '..'} or '/' in filename or chr(92) in filename
                or not filename.isprintable() or len(filename.encode()) > 255):
            raise HTTPException(422, 'Tên tệp không hợp lệ.')
        try:
            target = ReportTarget(ticker.strip().upper(), year)
            with TemporaryDirectory() as directory:
                path = Path(directory) / filename
                size = 0
                # Ghi theo từng phần và dừng ngay khi vượt giới hạn, không đọc cả tệp vào bộ nhớ.
                with path.open('xb') as output:
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > MAX_MANUAL_PDF_BYTES:
                            raise HTTPException(413, 'PDF vượt giới hạn 50 MiB.')
                        output.write(chunk)
                if kind != 'financial':
                    return await run_in_threadpool(runner.start, 'import-dividend-pdf', target.ticker,
                                                   target.year, pdf=path, kind=kind, published=published,
                                                   target_notice_id=target_notice_id)
                return await run_in_threadpool(runner.start, 'import-pdf', target.ticker,
                                               target.year, pdf=path, legal_name=legal_name)
        except (ValueError, CollectionError) as error:
            raise HTTPException(422, str(error)) from error
        except RuntimeError as error:
            raise HTTPException(409, str(error)) from error

    @app.get('/api/jobs/{job_id}')
    def get_job(request: Request, job_id: str):
        return _runner(request).get(job_id)

    @app.get('/api/data-issues')
    def data_issues(request: Request, include_history: bool = False, include_resolved: bool = False):
        runner = request.app.state.jobs
        jobs, warnings = runner.history() if runner is not None else ([], ['Chưa cấu hình lịch sử công việc; chỉ kiểm tra bản dữ liệu đã lưu.'])
        return {**request.app.state.reader.data_issues(jobs, include_history=include_history, include_resolved=include_resolved),
                'warnings': warnings, 'job_running': bool(runner and runner.active)}

    @app.get('/api/audit-events')
    def audit_events(request: Request, before_id: int | None = Query(default=None, gt=0),
                     limit: int = Query(default=50, ge=1, le=100)):
        from backend.storage.models import AuditEvent
        with request.app.state.reader.sessions() as db:
            query = select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)
            if before_id is not None:
                query = query.where(AuditEvent.id < before_id)
            return {'events': [{'id': row.id, 'event_type': row.event_type, 'entity_id': row.entity_id,
                                'actor': row.actor, 'created_at': row.created_at.isoformat(), 'payload': row.payload}
                               for row in db.scalars(query)]}
