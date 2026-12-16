"""SSC RDP public JSON API: bounded sessions, complete pagination and raw provenance."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
import re
from pathlib import Path
import time
from urllib.parse import urlencode

from backend.artifacts import save_source
from .models import CollectionError, CompanyQuery, ReportTarget, assurance, fold
from .transport import PublicSession, validate_url

TABLES = {'BCDKT': 'balance_sheet', 'BCKQKD': 'income_statement',
          'BCLCTT_TT': 'cash_flow_direct', 'BCLCTT_GT': 'cash_flow_indirect'}
CATEGORIES = ('FINANCIAL', 'PERIODIC_OTHER', 'ABNORMAL_24H', 'CBPH')
API = '/public-cbtt-api/ids-portal/v1/portal-public'


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode('utf-8')


def now():
    return datetime.now(timezone.utc).isoformat()


def response_data(raw, code='rdp_response_changed', *, preserve_decimals=True):
    """Validate the envelope before callers inspect data; never include session payloads in errors."""
    try:
        response = json.loads(raw, parse_float=str if preserve_decimals else float)
    except (ValueError, UnicodeError) as error:
        raise CollectionError(code, 'RDP trả JSON không hợp lệ') from error
    if (not isinstance(response, dict) or response.get('success') is False
            or response.get('code', 'SUCCESS') not in ('SUCCESS', '200')
            or not isinstance(response.get('data'), dict)):
        raise CollectionError(code, 'RDP trả lỗi hoặc đổi cấu trúc JSON')
    return response['data']


def validate_table_rows(rows, periods):
    """Reject malformed source rows before hashing, parsing or accepting completeness."""
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get('rowCd'), str)
                or not row['rowCd'].strip() or not isinstance(row.get('rowNameVi'), str)
                or not row['rowNameVi'].strip() or not isinstance(row.get('values'), dict)):
            raise CollectionError('rdp_table_shape', 'Dòng RDP thiếu định danh/nhãn/giá trị')
        key = (row['rowCd'], row['rowNameVi'])
        if key in seen:
            raise CollectionError('rdp_table_incomplete', 'Bảng RDP lặp dòng')
        seen.add(key)
        if set(row['values']) != set(periods):
            raise CollectionError('rdp_table_shape', 'Các cột RDP không khớp kỳ khai báo')
        for value in row['values'].values():
            if value is None:
                continue
            try:
                valid = type(value) in (str, int, float) and Decimal(str(value)).is_finite()
            except InvalidOperation:
                valid = False
            if not valid:
                raise CollectionError('rdp_table_shape', 'Giá trị RDP không hợp lệ')


class RdpClient:
    """Use the same public proof-of-work session as RDP, without browser cookies/accounts.

    Session credentials stay in memory. Work and expiry are bounded; a changed
    challenge fails explicitly instead of retrying indefinitely.
    """
    def __init__(self, config, observation=None):
        self.config = config
        self.base = config['base_url'].rstrip('/')
        validate_url(self.base, config['hosts'])
        self.http = PublicSession(config['hosts'], config.get('max_response_bytes', 8_000_000), label='RDP')
        self.token, self.expires = None, 0
        self.observation = observation
        self.artifacts = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.token = None
        self.http.close()

    def _session(self):
        raw, _ = self.http.request(self.base+'/api/v1/public/cbtt-captcha/challenge', {}, search_token=False)
        c = response_data(raw, 'rdp_session_changed', preserve_decimals=False)
        if (not isinstance(c, dict) or not all(c.get(k) for k in ('id', 'salt', 'mac', 'expiresAt'))
                or type(c.get('difficultyBits')) is not int or not 0 <= c['difficultyBits'] <= 22):
            raise CollectionError('rdp_session_changed', 'Giao thức phiên công khai RDP thay đổi')
        deadline = time.monotonic() + 15
        threshold = 1 << (256-c['difficultyBits'])
        for counter in range(20_000_000):
            if counter % 4096 == 0 and time.monotonic() > deadline:
                raise CollectionError('rdp_session_timeout', 'Khởi tạo phiên RDP vượt thời gian cho phép')
            digest = hashlib.sha256(f"{c['id']}|{c['salt']}|{counter}".encode()).digest()
            if int.from_bytes(digest, 'big') < threshold:
                break
        else:
            raise CollectionError('rdp_session_timeout', 'Khởi tạo phiên RDP vượt giới hạn')
        raw, _ = self.http.request(self.base+'/api/v1/public/cbtt-captcha/redeem',
            {k: c[k] for k in ('id', 'salt', 'mac', 'expiresAt', 'difficultyBits')} | {'counter': counter}, search_token=False)
        result = response_data(raw, 'rdp_session_changed', preserve_decimals=False)
        expiry = result.get('expiresAt')
        if (not isinstance(result.get('token'), str) or not result['token'].strip()
                or type(expiry) not in (int, float) or not math.isfinite(expiry)
                or expiry / 1000 <= time.time() + 15):
            raise CollectionError('rdp_session_changed', 'RDP không cấp phiên công khai hợp lệ')
        self.token, self.expires = result['token'], result['expiresAt']/1000

    def raw(self, path, *, pdf=False):
        if not path.startswith(API+'/'):
            raise ValueError('RDP chỉ nhận đường API công khai đã đăng ký')
        for attempt in range(2):
            if self.token is None or self.expires <= time.time()+15:
                self._session()
            try:
                return self.http.request(self.base+path,
                    request_headers={'X-Captcha-Token': self.token},
                    content_types=('application/pdf', 'application/octet-stream') if pdf else ('application/json',))
            except ValueError as error:
                if attempt == 0 and str(error) == 'RDP HTTP 401':
                    self.token = None
                    continue
                raise CollectionError('rdp_http_error', str(error)) from error

    def get(self, path, **query):
        url = API+path+('?' + urlencode(query) if query else '')
        raw, final = self.raw(url)
        if self.observation is not None:
            self.observation.mkdir(parents=True, exist_ok=True)
            name = f'{len(self.artifacts):04d}.json'
            save_source(self.observation/name, raw)
            self.artifacts.append({'path': name, 'url': final, 'sha256': hashlib.sha256(raw).hexdigest()})
        # Decimal text avoids a float round-trip before source values enter normalization.
        return response_data(raw)

    def pages(self, path, **query):
        records, seen, total, page_count = [], set(), None, None
        for page in range(self.config.get('max_pages', 100)):
            data = self.get(path, **query, page=page, size=100)
            if not isinstance(data, dict) or not isinstance(data.get('content'), list):
                raise CollectionError('rdp_catalog_shape', 'Danh mục RDP đổi cấu trúc')
            if page == 0:
                total, page_count = data.get('totalElements'), data.get('totalPages')
                if type(total) is not int or type(page_count) is not int or total < 0 or page_count < 0:
                    raise CollectionError('incomplete_catalog', 'RDP thiếu tổng tin/phân trang')
            if (data.get('number') != page or data.get('totalElements') != total or data.get('totalPages') != page_count
                    or page_count > self.config.get('max_pages', 100)):
                raise CollectionError('incomplete_catalog', 'Danh mục RDP thay đổi hoặc vượt giới hạn')
            for row in data['content']:
                if not isinstance(row, dict):
                    raise CollectionError('rdp_catalog_shape', 'Dòng danh mục RDP không hợp lệ')
                identifier = row.get('disclosureId', row.get('companyId'))
                if type(identifier) is not int or identifier <= 0 or identifier in seen:
                    raise CollectionError('incomplete_catalog', 'Danh mục RDP thiếu/lặp định danh')
                seen.add(identifier)
                records.append(row)
            if page+1 >= max(1, page_count):
                if len(records) != total:
                    raise CollectionError('incomplete_catalog', 'Chưa đọc đủ danh mục RDP')
                return records
        raise CollectionError('catalog_limit', 'Danh mục RDP vượt giới hạn')

    def company(self, ticker):
        rows = self.pages('/companies', ticker=ticker, languageCd='VI')
        matches = [r for r in rows if r.get('ticker') == ticker]
        if len(matches) != 1:
            raise CollectionError('rdp_company_ambiguous', 'Không xác định duy nhất doanh nghiệp RDP')
        return matches[0]

    def disclosures(self, ticker, category='FINANCIAL'):
        # companyName is the public UI's combined name/ticker/tax-code filter.
        # It is fuzzy: only exact ticker matches can become source candidates.
        rows = self.pages('/disclosures', category=category, companyName=ticker,
                          languageCd='VI', sort='approvalDate', direction='DESC', subjectType='COMPANY')
        return [r for r in rows if r.get('ticker') == ticker]

    def financial_table(self, company_id, kind, year):
        rows, periods, expected = [], None, None
        for page in range(self.config.get('max_table_pages', 30)):
            data = self.get('/disclosures/financial-data', companyProfileId=company_id,
                reportType=kind, periodType='YEAR', baseYear=year, offset='BEFORE', pageSize=500, page=page)
            if not isinstance(data, dict):
                raise CollectionError('rdp_table_shape', 'Bảng RDP không phải đối tượng JSON')
            if page == 0:
                periods, expected = data.get('periods'), data.get('totalRecords')
                pages = data.get('totalPages')
                if (not isinstance(periods, list)
                        or any(not isinstance(period, str) or not re.fullmatch(r'[0-9]{4}', period) for period in periods)
                        or len(set(periods)) != len(periods)
                        or (expected != 0 and str(year) not in periods)
                        or type(expected) is not int or expected < 0 or type(pages) is not int
                        or pages < 0 or pages > self.config.get('max_table_pages', 30)):
                    raise CollectionError('rdp_table_shape', 'Bảng RDP thiếu kỳ/tổng dòng/phân trang')
            if (data.get('periods') != periods or data.get('totalRecords') != expected
                    or data.get('baseYear') != year or data.get('totalPages') != pages
                    or not isinstance(data.get('rows'), list)):
                raise CollectionError('rdp_table_changed', 'Bảng RDP thay đổi trong khi phân trang')
            rows.extend(data['rows'])
            if page+1 >= max(1, pages):
                if len(rows) != expected:
                    raise CollectionError('rdp_table_incomplete', 'Bảng RDP thiếu dòng')
                validate_table_rows(rows, periods)
                return {'statement_type': TABLES[kind], 'periods': periods, 'rows': rows,
                        'total_records': expected, 'pages_visited': page+1}
        raise CollectionError('rdp_table_incomplete', 'Bảng RDP vượt giới hạn trang')


def report_candidates(records):
    result = []
    for row in records:
        # Imported IDS titles include the fiscal year; newer RDP titles omit it.
        # The explicit API year must agree with any year in the title.
        title = re.fullmatch(r'bao cao tai chinh hop nhat\s*(?:-\s*)?nam(?:\s+(20\d{2}))?', fold(row.get('titleVn') or ''))
        year = row.get('reportYear')
        if (row.get('reportQuarter') == 5 and type(year) is int and title
                and (not title[1] or int(title[1]) == year)
                and assurance(row.get('summaryVn') or '') not in ('unreviewed', 'reviewed', 'ambiguous')):
            result.append(row)
    return result


def search_reports(ticker, registry):
    CompanyQuery(ticker)
    with RdpClient(registry['rdp']) as client:
        company = client.company(ticker)
        records = client.disclosures(ticker)
    return {'ticker': ticker, 'company_name': company['nameVn'], 'record_count': len(records),
            'catalog_url': registry['rdp']['catalog_url'],
            'reports': [{'record_id': 'rdp-'+str(r['disclosureId']), 'company_name': r['companyName'],
                'report_type': r['titleVn'], 'scope': 'consolidated', 'summary': r.get('summaryVn', ''),
                'fiscal_year': r['reportYear'], 'published_at': r.get('approvalDate'),
                'context_status': 'pending_detail_verification'} for r in report_candidates(records)]}


def search_company(target, registry):
    result = search_reports(target.ticker, registry)
    matches = [r for r in result['reports'] if r['fiscal_year'] == target.year]
    if len(matches) != 1:
        raise CollectionError('ambiguous_report_versions' if matches else 'report_not_found', 'Không có đúng một báo cáo RDP khớp')
    return {**result, 'fiscal_year': target.year, 'scope': target.scope, 'published_at': matches[0]['published_at']}


def disclosure_page_url(record_id):
    """The SSC page establishes its public session before opening attachments."""
    if isinstance(record_id, str) and re.fullmatch(r'rdp-[1-9][0-9]{0,18}', record_id):
        identifier = record_id.removeprefix('rdp-')
        return f'https://rdp.ssc.gov.vn/public/cbtt/ctdc/ctdc-tracuutincongbo-detail/{identifier}'
    return None


def collect_ssc(target, registry, workspace, selected_id=None):
    """Collect structured tables, without claiming they belong to an audited filing.

    RDP's public financial-data endpoint currently omits filing id, scope and
    assurance. The requested filing is retained separately; publication must
    remain blocked until that linkage can be independently verified.
    """
    validate_url(registry['rdp']['base_url'], registry['rdp']['hosts'])
    workspace = Path(workspace)
    folder = workspace/'data/raw/rdp/observations'/f'{target.ticker}-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}'
    folder.mkdir(parents=True)
    status = {'status': 'started', 'started_at': now(), 'ticker': target.ticker}
    try:
        with RdpClient(registry['rdp'], folder) as client:
            company = client.company(target.ticker)
            records = client.disclosures(target.ticker)
            matches = [r for r in report_candidates(records) if
                ('rdp-'+str(r['disclosureId']) == selected_id if selected_id else r['reportYear'] == target.year)]
            if len(matches) != 1:
                raise CollectionError('ambiguous_report_versions' if matches else 'report_not_found',
                    'Không có đúng một BCTC năm hợp nhất khớp RDP', {'candidates': matches})
            selected = matches[0]
            year = selected['reportYear']
            ReportTarget(target.ticker, year)
            detail = client.get('/disclosures/'+str(selected['disclosureId']))
            if detail.get('id') != selected['disclosureId'] or fold(detail.get('companyNameVi', '')) != fold(company['nameVn']):
                raise CollectionError('rdp_context_mismatch', 'Chi tiết RDP không khớp doanh nghiệp/tin đã chọn')
            tables = {key: client.financial_table(company['companyId'], key, year) for key in TABLES}
            context = {'verified': False, 'legal_name': company['nameVn'], 'company_profile_id': company['companyId'],
                'fiscal_year': year, 'scope': 'unknown', 'assurance': 'unknown', 'cash_flow_method': None,
                'fields': [], 'issues': ['rdp_table_filing_link_unverified'],
                'reason': 'API bảng RDP chưa cung cấp bản công bố, phạm vi hợp nhất/riêng và tình trạng kiểm toán của các giá trị.'}
            payload = {'ticker': target.ticker, 'fiscal_year': year, 'scope': 'consolidated',
                       'company': company, 'catalog_record': selected, 'detail': detail, 'context': context, 'tables': tables}
            raw = encode(payload)
            digest = hashlib.sha256(raw).hexdigest()
            path = workspace/'data/raw/rdp/reports'/f'{digest}.json'
            save_source(path, raw)
            work = workspace/'runtime/processing'/f'{target.ticker}-{year}-rdp-{digest[:12]}'
            work.mkdir(parents=True, exist_ok=True)
            source = {'ticker': target.ticker, 'fiscal_year': year, 'scope': 'consolidated',
                'requested_scope': 'consolidated', 'sha256': digest, 'path': str(path.relative_to(workspace)),
                'source_format': 'rdp_json_tables', 'acquisition_mode': 'automatic_rdp_catalog',
                'context': context, 'context_status': 'unverified_table_filing_link',
                'catalog_url': registry['rdp']['catalog_url'],
                'url': client.base+'/public/cbtt/ctdc/ctdc-tracuuctdc-detail/'+str(company['companyId']),
                'selected_record_id': 'rdp-'+str(selected['disclosureId']), 'published_at': selected.get('approvalDate'),
                'retrieved_at': now(), 'observation_path': str(folder.relative_to(workspace)),
                'artifacts': client.artifacts, 'discovery': {'complete': True, 'records': records, 'record_count': len(records)},
                'collector_code_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                'source_config_sha256': hashlib.sha256(encode(registry['rdp'])).hexdigest()}
            (work/'source.json').write_bytes(encode(source))
            status.update(status='collected', work_dir=str(work), context_status=source['context_status'])
            return work
    except Exception as error:
        status.update(status='failed', error_code=getattr(error, 'code', type(error).__name__), error=str(error))
        raise
    finally:
        status['finished_at'] = now()
        (folder/'collection.json').write_bytes(encode(status))


def collect_catalog(ticker, registry, workspace):
    """Observe all public disclosure categories with independent completeness checks."""
    from .rdp_disclosures import catalog_record
    CompanyQuery(ticker)
    workspace = Path(workspace)
    root = workspace/'data/raw/rdp/watchlist'/f'{ticker}-{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}'
    payload = {'schema_version': 1, 'provider': 'ssc_rdp', 'ticker': ticker,
        'catalog_url': registry['rdp']['catalog_url'], 'retrieved_at': now(), 'requested_sections': list(CATEGORIES),
        'catalogs': [], 'records': [], 'errors': [], 'status': 'incomplete',
        'collector_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    with RdpClient(registry['rdp'], root) as client:
        for category in CATEGORIES:
            start = len(client.artifacts)
            try:
                rows = client.disclosures(ticker, category)
                snapshots = [{**a, 'path': str((root/a['path']).relative_to(workspace))} for a in client.artifacts[start:]]
                payload['catalogs'].append({'section': category, 'complete': True, 'record_count': len(rows),
                    'pages_visited': len(snapshots), 'expected_pages': len(snapshots), 'snapshots': snapshots})
                for row in rows:
                    cells = catalog_record(row)['cells']
                    payload['records'].append({'record_id': 'rdp-'+str(row['disclosureId']), 'section': category,
                        'ticker': ticker, 'company_name': cells[4], 'report_type': cells[3], 'summary': cells[5],
                        'published_at': cells[6], 'cells': cells, 'catalog_url': registry['rdp']['catalog_url']})
            except (CollectionError, ValueError) as error:
                payload['errors'].append({'section': category, 'reason': getattr(error, 'code', type(error).__name__)})
    payload['status'] = 'complete' if not payload['errors'] else 'incomplete'
    raw = encode(payload)
    path = root/'catalog.json'
    save_source(path, raw)
    return {**payload, 'source': {'path': str(path.relative_to(workspace)), 'sha256': hashlib.sha256(raw).hexdigest()}}
