"""Các thao tác theo dõi do người dùng chủ động chọn và cập nhật."""
import json
from pathlib import Path
from typing import Literal
from fastapi import HTTPException, Request, Path as ApiPath, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.collection.models import CompanyQuery, CollectionError
from backend.storage import watchlist
from backend.storage.models import DisclosureObservation
from backend.api.service import verified_file


class WatchRequest(BaseModel):
    ticker: str = Field(min_length=1, max_length=12)


def register_routes(app, settings):
    @app.get('/api/watchlist')
    def workspace(request: Request):
        reader = request.app.state.reader
        return watchlist.workspace(reader.sessions, reader, request.state.identity['username'])

    @app.post('/api/watchlist', status_code=201)
    def add(request: Request, payload: WatchRequest):
        ticker = payload.ticker.strip().upper()
        try:
            CompanyQuery(ticker)
            reader = request.app.state.reader
            registry_path = getattr(settings, 'source_registry', None)
            registry = json.loads(Path(registry_path).read_text()) if registry_path else {}
            name = (registry.get('sources', {}).get(ticker) or {}).get('legal_name')
            if not name:
                name = next((r['company_name'] for r in reader.reports() if r['ticker'] == ticker and r.get('company_name')), None)
            if not name and registry_path:
                from backend.collection.rdp import search_reports
                result = search_reports(ticker, registry)
                names = {r['company_name'].strip() for r in result['reports'] if r['company_name'].strip()}
                if result.get('company_name'):
                    names.add(result['company_name'].strip())
                if len(names) == 1:
                    name = names.pop()
            if not name:
                raise ValueError('Chưa xác định doanh nghiệp từ kho dữ liệu hoặc danh mục SSC')
            owner = request.state.identity['username']
            watchlist.add_company(reader.sessions, ticker, name, owner)
            return watchlist.require_company(reader.sessions, ticker, owner)
        except CollectionError as error:
            raise HTTPException(422, f'Chưa thêm được doanh nghiệp: {error}') from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.delete('/api/watchlist/{ticker}')
    def remove(request: Request, ticker: str = ApiPath(pattern=r'^[A-Z0-9]{1,12}$')):
        return watchlist.remove_company(request.app.state.reader.sessions, ticker,
                                        request.state.identity['username'])

    @app.get('/api/watchlist/{ticker}/observations/{observation_id}/source')
    def source(request: Request, ticker: str = ApiPath(pattern=r'^[A-Z0-9]{1,12}$'), observation_id: int = ApiPath(gt=0)):
        reader = request.app.state.reader
        with reader.sessions() as db:
            row = db.get(DisclosureObservation, observation_id)
            if row is None or row.ticker != ticker:
                raise HTTPException(404, 'Không tìm thấy quan sát công bố')
            ref = row.payload['source']
            provider = row.payload.get('provider')
        root = reader.workspace/('data/raw/rdp/watchlist' if provider == 'ssc_rdp' else 'data/raw/ssc/watchlist')
        path = verified_file(reader.workspace/ref['path'], root, ref['sha256'])
        return FileResponse(path, media_type='application/json', headers={'X-Content-Type-Options': 'nosniff'})

    @app.get('/api/report-comparison')
    def comparison(request: Request, before_id: int = Query(gt=0), after_id: int = Query(gt=0),
                   mode: Literal['approved', 'preview'] = 'approved'):
        try:
            return request.app.state.reader.compare_versions(before_id, after_id, mode)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
