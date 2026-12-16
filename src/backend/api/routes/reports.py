"""Đọc, duyệt, xóa, xuất CSV và truy xuất chứng từ nguồn của các lượt BCTC."""
from contextlib import nullcontext
from fastapi import HTTPException, Path as ApiPath, Request
from fastapi.responses import FileResponse, Response

from backend.storage.reviews import review_candidate, approve_report, approve_core_metrics, ReviewConflict
from backend.storage.runs import delete_run
from backend.api.service import export_csv
from backend.api.schemas import ReviewRequest, CoreMetricsReviewRequest, ReportReviewRequest, DeleteRunRequest


def _review(action, request, target_id, payload):
    """Người duyệt lấy từ phiên đăng nhập, không lấy tên frontend gửi lên; đổi lỗi nghiệp vụ thành mã HTTP."""
    try:
        return action(request.app.state.reader.sessions, target_id,
                      **payload.model_dump(exclude={'reviewer'}),
                      reviewer=request.state.identity['username'])
    except ReviewConflict as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


def register_routes(app):
    @app.post('/api/candidates/{candidate_id}/reviews', status_code=201)
    def review(request: Request, payload: ReviewRequest, candidate_id: int = ApiPath(gt=0)):
        return _review(review_candidate, request, candidate_id, payload)

    @app.post('/api/reports/{run_id}/metric-reviews', status_code=201)
    def review_core_metrics(request: Request, payload: CoreMetricsReviewRequest, run_id: int = ApiPath(gt=0)):
        return _review(approve_core_metrics, request, run_id, payload)

    @app.post('/api/reports/{run_id}/reviews', status_code=201)
    def review_report(request: Request, payload: ReportReviewRequest, run_id: int = ApiPath(gt=0)):
        return _review(approve_report, request, run_id, payload)

    @app.get('/api/reports')
    def reports(request: Request):
        return {'reports': request.app.state.reader.reports()}

    @app.get('/api/reports/{run_id}')
    def report(request: Request, run_id: int = ApiPath(gt=0)):
        return request.app.state.reader.report(run_id)

    @app.delete('/api/reports/{run_id}')
    def delete_report(request: Request, payload: DeleteRunRequest, run_id: int = ApiPath(gt=0)):
        jobs = request.app.state.jobs
        # Dùng chung khóa với thao tác tạo tác vụ để không có tác vụ mới bắt đầu giữa lúc kiểm tra và commit; nếu không, collector có thể tạo lại lượt vừa xóa.
        with jobs.lock if jobs is not None else nullcontext():
            if jobs is not None and jobs.active:
                raise HTTPException(409, 'Đang có công việc chạy. Chờ hoàn tất trước khi xóa lượt xử lý.')
            try:
                return delete_run(request.app.state.reader.sessions, run_id, **payload.model_dump(),
                                  actor=request.state.identity['username'])
            except ReviewConflict as error:
                raise HTTPException(409, str(error)) from error

    @app.get('/api/reports/{run_id}/export.csv')
    def export(request: Request, run_id: int = ApiPath(gt=0), approved_only: bool = False):
        data = request.app.state.reader.report(run_id)
        return Response(export_csv(data, approved_only), media_type='text/csv; charset=utf-8',
                        headers={'Content-Disposition': f'attachment; filename="report-{run_id}-{"approved" if approved_only else "candidates"}.csv"'})

    @app.get('/api/reports/{run_id}/source')
    def source(request: Request, run_id: int = ApiPath(gt=0), attachment: bool = False):
        try:
            path = request.app.state.reader.source_file(run_id, attachment)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return FileResponse(path, media_type='application/pdf' if path.suffix.lower() == '.pdf' else 'application/json',
                            headers={'X-Content-Type-Options': 'nosniff'})
