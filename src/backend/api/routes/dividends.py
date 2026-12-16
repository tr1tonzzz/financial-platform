"""Bộ nguồn cổ tức: đọc, gắn PDF, duyệt, lưu/xóa lần phân tích và truy xuất chứng từ nguồn."""
import hashlib
import json
from fastapi import HTTPException, Path as ApiPath, Query, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy import select

from backend.storage.reviews import ReviewConflict
from backend.api.schemas import (CashScenarioRequest, DividendPdfLink, DividendReviewRequest, SaveAnalysisRequest,
                                 DeleteSavedAnalysisRequest)


def register_routes(app):
    @app.get('/api/dividends/{ticker}')
    def dividend_ledger(request: Request, ticker: str):
        from backend.storage.dividends import read_collection
        with request.app.state.reader.sessions() as db:
            return {'ledger': read_collection(db, ticker.upper())}

    @app.get('/api/dividend-collections')
    def dividend_collections(request: Request):
        from backend.storage.dividends import list_collections
        with request.app.state.reader.sessions() as db:
            return {'collections': list_collections(db)}

    @app.get('/api/dividend-collections/{collection_id}')
    def dividend_collection(request: Request, collection_id: int = ApiPath(gt=0)):
        from backend.storage.models import DividendCollection
        from backend.storage.dividends import read_collection
        with request.app.state.reader.sessions() as db:
            row = db.get(DividendCollection, collection_id)
            if row is None:
                raise LookupError('Không tìm thấy bộ nguồn cổ tức')
            return {'ledger': read_collection(db, row.ticker, collection_id)}

    @app.post('/api/dividend-collections/{collection_id}/pdf-link', status_code=201)
    def link_pdf(request: Request, payload: DividendPdfLink, collection_id: int = ApiPath(gt=0)):
        from backend.storage.dividends import link_reviewed_pdf
        reader = request.app.state.reader
        try:
            identifier = link_reviewed_pdf(reader.sessions, reader.workspace, collection_id,
                                           payload.sha256, payload.target_notice_id)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {'dividend_collection_id': identifier}

    @app.post('/api/dividend-collections/{collection_id}/reviews', status_code=201)
    def dividend_review(request: Request, payload: DividendReviewRequest, collection_id: int = ApiPath(gt=0)):
        from backend.storage.dividends import review_collection
        try:
            return review_collection(request.app.state.reader.sessions, collection_id,
                                     **payload.model_dump(exclude={'reviewer'}),
                                     reviewer=request.state.identity['username'])
        except ReviewConflict as error:
            raise HTTPException(409, str(error)) from error
        except (ValueError, TypeError, KeyError) as error:
            raise HTTPException(422, str(error)) from error

    @app.post('/api/dividend-collections/{collection_id}/review-plan')
    def dividend_review_plan(request: Request, payload: dict, collection_id: int = ApiPath(gt=0)):
        """Xem trước đúng các mục của lô; không tạo quyết định hoặc đổi nguồn."""
        from backend.storage.models import DividendCollection
        from backend.dividends.events import review_plan
        with request.app.state.reader.sessions() as db:
            row = db.get(DividendCollection, collection_id)
            if row is None:
                raise HTTPException(404, 'Không tìm thấy bộ nguồn cổ tức')
            try:
                return {'review_plan': review_plan(row.payload, payload)}
            except (ValueError, TypeError, KeyError, AttributeError) as error:
                raise HTTPException(422, 'Cấu trúc xác nhận sửa/hủy không hợp lệ') from error

    @app.post('/api/cash-scenarios')
    def cash_scenarios(payload: CashScenarioRequest):
        """Tính kịch bản trên giả định gửi lên; không chạm cơ sở dữ liệu."""
        from backend.dividends.analysis import cash_scenarios
        return {'scenarios': cash_scenarios([item.model_dump() for item in payload.scenarios])}

    @app.post('/api/dividend-analyses', status_code=201)
    def save_dividend(request: Request, payload: SaveAnalysisRequest):
        from backend.storage.dividends import save_analysis
        if payload.selection.kind != 'dividend':
            raise HTTPException(422, 'Chỉ lưu phân tích cổ tức ở endpoint này')
        try:
            # Tính lại trên server và so snapshot: chỉ lưu khi đầu vào/duyệt chưa đổi so với màn hình người dùng xem.
            analysis = request.app.state.reader.analyze(**payload.selection.model_dump())
            if analysis['snapshot_id'] != payload.expected_snapshot:
                raise HTTPException(409, 'Đầu vào hoặc quyết định duyệt đã đổi; tính lại trước khi lưu')
            return save_analysis(request.app.state.reader.sessions, analysis, payload.note,
                                 request.state.identity['username'])
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.get('/api/dividend-analyses')
    def dividend_analyses(request: Request, ticker: str = Query(min_length=1, max_length=12)):
        from backend.storage.models import DividendAnalysis
        with request.app.state.reader.sessions() as db:
            owner = request.state.identity['username']
            entries = db.scalars(select(DividendAnalysis).where(
                                     DividendAnalysis.owner_username == owner.casefold(),
                                     DividendAnalysis.payload['ticker'].astext == ticker.upper())
                                 .order_by(DividendAnalysis.id.desc()).limit(50)).all()
            return {'analyses': [{'id': r.id, 'snapshot_id': r.snapshot_id, 'note': r.note,
                    'created_at': r.created_at.isoformat()} for r in entries]}

    @app.get('/api/dividend-analyses/{analysis_id}')
    def dividend_analysis(request: Request, analysis_id: int = ApiPath(gt=0), download: bool = False, bundle: bool = False):
        from backend.storage.models import DividendAnalysis
        from backend.dividends import saved_analysis_compatibility
        with request.app.state.reader.sessions() as db:
            row = db.scalar(select(DividendAnalysis).where(
                DividendAnalysis.id == analysis_id,
                DividendAnalysis.owner_username == request.state.identity['username'].casefold()))
            if row is None:
                raise LookupError('Không tìm thấy lần phân tích cổ tức')
            content = {'analysis': row.payload, 'user_note': row.note,
                       'compatibility': saved_analysis_compatibility(row.payload)}
            if bundle:
                from backend.dividends.export import audit_package
                return Response(audit_package(content), media_type='application/zip',
                                headers={'Content-Disposition': f'attachment; filename="dividend-{analysis_id}.zip"'})
            if download:
                return Response(json.dumps(content, ensure_ascii=False, indent=2), media_type='application/json',
                                headers={'Content-Disposition': f'attachment; filename="dividend-{analysis_id}.json"'})
            return content

    @app.delete('/api/dividend-analyses/{analysis_id}')
    def delete_dividend_analysis(request: Request, payload: DeleteSavedAnalysisRequest, analysis_id: int = ApiPath(gt=0)):
        from backend.storage.dividends import delete_analysis
        try:
            return delete_analysis(request.app.state.reader.sessions, analysis_id, payload.expected_snapshot,
                                   request.state.identity['username'])
        except ReviewConflict as error:
            raise HTTPException(409, str(error)) from error

    @app.get('/api/dividend-collections/{collection_id}/sources/{sha256}')
    def dividend_source(request: Request, collection_id: int, sha256: str):
        from backend.storage.models import DividendCollection
        from backend.storage.dividends import source_path
        with request.app.state.reader.sessions() as db:
            row = db.get(DividendCollection, collection_id)
            if row is None:
                raise LookupError('Không tìm thấy bộ nguồn cổ tức')
            refs = [ref for ref in row.payload['provenance'] if ref['sha256'] == sha256]
            if not refs:
                raise LookupError('Nguồn không thuộc bộ dữ liệu cổ tức')
            try:
                path = source_path(request.app.state.reader.workspace, refs[0])
            except ValueError as error:
                raise LookupError('Không tìm thấy nguồn đã lưu') from error
            if not path.is_file():
                raise LookupError('Không tìm thấy nguồn đã lưu')
            # Băm lại tệp trước khi trả: tệp bị sửa sau khi thu thì không còn là chứng từ gốc.
            if hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
                raise HTTPException(409, 'Hash nguồn cổ tức đã đổi')
            # Trả HTML nguồn như văn bản; không cho script website chạy trong origin ứng dụng.
            return FileResponse(path, media_type='application/pdf' if path.suffix == '.pdf' else 'text/plain',
                                headers={'X-Content-Type-Options': 'nosniff'})
