"""Tùy chọn thu thập, nhóm so sánh do người dùng chọn và tra cứu doanh nghiệp trên SSC RDP."""
import json
from datetime import datetime, timezone
from fastapi import HTTPException, Query, Request

from backend.collection.models import (MIN_FISCAL_YEAR, MAX_FISCAL_YEAR, MIN_DIVIDEND_YEAR,
                                      FINANCIAL_TICKER_PATTERN, DIVIDEND_TICKER_PATTERN)
from backend.storage.reviews import ReviewConflict
from backend.api.schemas import IndustryCatalogRequest


def register_routes(app, settings, registry, groups):
    @app.get('/api/collection-options')
    def collection_options():
        return {'year_min': MIN_FISCAL_YEAR, 'year_max': MAX_FISCAL_YEAR,
                'default_year': datetime.now(timezone.utc).year - 1,
                'source': 'ssc', 'scope': 'consolidated',
                'kinds': {
                    'financial': {'year_min': MIN_FISCAL_YEAR, 'year_max': MAX_FISCAL_YEAR,
                                  'ticker_pattern': FINANCIAL_TICKER_PATTERN},
                    'dividend': {'year_min': MIN_DIVIDEND_YEAR, 'year_max': datetime.now(timezone.utc).year,
                                 'ticker_pattern': DIVIDEND_TICKER_PATTERN}}}

    @app.get('/api/comparison-groups')
    def group_catalog(request: Request):
        from backend.analytics import MAX_COMPARISON_COMPANIES
        report_reader = request.app.state.reader
        catalog = report_reader.industry_catalog() if hasattr(report_reader, 'industry_catalog') else {'groups': groups}
        available = {r['ticker'] for r in report_reader.reports() if r['scope'] == 'consolidated'}
        return {'max_companies': MAX_COMPARISON_COMPANIES,
                'groups': [{**group, 'available_tickers': [t for t in group['tickers'] if t in available],
                            'missing_tickers': [t for t in group['tickers'] if t not in available]}
                           for group in catalog['groups']]}

    @app.get('/api/industry-catalog')
    def industry_catalog(request: Request):
        return {**request.app.state.reader.industry_catalog(), 'tickers': sorted(registry.get('sources', {}))}

    @app.post('/api/industry-catalog')
    def update_industry_catalog(request: Request, payload: IndustryCatalogRequest):
        from backend.storage.industry_catalog import save_catalog
        try:
            return {**save_catalog(request.app.state.reader.sessions, registry,
                                   payload.expected_revision, [group.model_dump() for group in payload.groups],
                                   request.state.identity['username']),
                    'tickers': sorted(registry.get('sources', {}))}
        except ReviewConflict as error:
            raise HTTPException(409, str(error)) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.get('/api/companies/search')
    def search(ticker: str = Query(min_length=1, max_length=12),
               year: int | None = Query(default=None, ge=MIN_FISCAL_YEAR, le=MAX_FISCAL_YEAR)):
        from backend.collection.models import CollectionError, ReportTarget
        # Import trong hàm để tra cứu luôn dùng hàm hiện hành của module rdp (test có thể thay thế).
        from backend.collection.rdp import search_company, search_reports
        try:
            # Đọc lại registry mỗi lần tra cứu để nhận nguồn vừa đăng ký mà không cần khởi động lại API.
            current_registry = json.loads(settings.source_registry.read_text(encoding='utf-8'))
            ticker = ticker.strip().upper()
            if year is None:
                return search_reports(ticker, current_registry)
            return search_company(ReportTarget(ticker, year), current_registry)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        except CollectionError as error:
            status = 404 if error.code == 'report_not_found' else 409 if error.code == 'ambiguous_report_versions' else 502
            raise HTTPException(status, str(error)) from error
