"""Phân tích một doanh nghiệp, so sánh nhóm, phân tích cổ tức và nhận định đã lưu."""
import json

from fastapi import HTTPException, Path as ApiPath, Query, Request
from fastapi.responses import Response

from backend.api.schemas import AnalyticsRequest, DeleteSavedAnalysisRequest, SaveAnalysisRequest
from backend.storage.reviews import ReviewConflict


def register_routes(app):
    @app.post('/api/analytics')
    def analytics(request: Request, payload: AnalyticsRequest):
        try:
            return request.app.state.reader.analyze(**payload.analyze_arguments())
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.post('/api/analyses', status_code=201)
    def save_analysis(request: Request, payload: SaveAnalysisRequest):
        from backend.storage.saved_analyses import KINDS, save_analysis
        if payload.selection.kind not in KINDS:
            raise HTTPException(422, 'Chỉ lưu phân tích hoặc so sánh tài chính ở endpoint này')
        selection = payload.selection.analyze_arguments()
        try:
            # Tính lại trên server: chỉ lưu khi đầu vào/duyệt chưa đổi so với màn hình người dùng xem.
            analysis = request.app.state.reader.analyze(**selection)
            if analysis['snapshot_id'] != payload.expected_snapshot:
                raise HTTPException(409, 'Đầu vào hoặc quyết định duyệt đã đổi; tính lại trước khi lưu')
            return save_analysis(request.app.state.reader.sessions, selection, analysis, payload.note,
                                 request.state.identity['username'])
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.get('/api/analyses')
    def saved_analyses(request: Request, ticker: str = Query(min_length=1, max_length=12)):
        from backend.storage.saved_analyses import list_analyses
        return {'analyses': list_analyses(request.app.state.reader.sessions,
                                          request.state.identity['username'], ticker)}

    @app.get('/api/analyses/{analysis_id}')
    def saved_analysis(request: Request, analysis_id: int = ApiPath(gt=0), download: bool = False):
        from backend.storage.saved_analyses import current_status, read_analysis
        saved = read_analysis(request.app.state.reader.sessions, analysis_id, request.state.identity['username'])
        try:
            recomputed = request.app.state.reader.analyze(**saved['selection'])
        except (ValueError, LookupError):
            # Bản dữ liệu đã bị xóa hoặc lựa chọn không còn hợp lệ: vẫn trả số đã lưu.
            recomputed = None
        content = {**saved, 'current': current_status(saved['analysis'], recomputed)}
        if download:
            return Response(json.dumps(content, ensure_ascii=False, indent=2), media_type='application/json',
                            headers={'Content-Disposition': f'attachment; filename="analysis-{analysis_id}.json"'})
        return content

    @app.delete('/api/analyses/{analysis_id}')
    def delete_saved_analysis(request: Request, payload: DeleteSavedAnalysisRequest,
                              analysis_id: int = ApiPath(gt=0)):
        from backend.storage.saved_analyses import delete_analysis
        try:
            return delete_analysis(request.app.state.reader.sessions, analysis_id, payload.expected_snapshot,
                                   request.state.identity['username'])
        except ReviewConflict as error:
            raise HTTPException(409, str(error)) from error
