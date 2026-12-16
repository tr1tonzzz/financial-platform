"""Discovery VSDC theo mã cổ phiếu → danh mục TCĐK đủ trang → thông báo có hash."""
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import urlencode, urljoin, urlsplit

from backend.collection.html import Document
from backend.collection.transport import validate_url, PublicSession
from backend.collection.models import MIN_DIVIDEND_YEAR, DIVIDEND_TICKER_PATTERN


class VSDCError(ValueError):
    pass


class Session(PublicSession):
    """Giữ hợp đồng adapter VSDC trên phiên HTTP công khai dùng chung."""
    def __init__(self, hosts, max_bytes=8_000_000):
        super().__init__(hosts, max_bytes, label='VSDC', error_type=VSDCError)


def article_links(root):
    found = {}
    for row in root.all('li'):
        stamps = row.all(cls='time-news')
        stamp = re.search(r'(\d{1,2}/\d{1,2}/\d{4})', stamps[0].text()) if stamps else None
        published = datetime.strptime(stamp.group(1), '%d/%m/%Y').date().isoformat() if stamp else None
        for a in row.all('a'):
            match = re.fullmatch(r'/(?:vi/)?ad1?/(\d+)', a.attrs.get('href', ''))
            if match:
                identifier = match.group(1)
                found[identifier] = {'notice_id': identifier, 'title': ' '.join(a.text().split()),
                                     'catalog_date': published, 'url_path': a.attrs['href']}
    return list(found.values())


def page_numbers(root, kind='TCDK'):
    if kind not in {'TCDK', 'THQ'}:
        raise VSDCError('Loại phân trang VSDC chưa được hỗ trợ')
    values = [int(n) for node in root.all('button') for n in
              re.findall(r'changePage_'+kind+r'\((\d+)\)', node.attrs.get('onclick', ''))]
    if not values:
        raise VSDCError('Không xác minh được phân trang TCĐK của VSDC')
    return max(values)


def rights_links(root, ticker):
    """Danh mục THQ có ngày quyền, không có ngày công bố; giữ hai khái niệm riêng."""
    headers = [' '.join(h.text().split()) for h in root.all('th')]
    if headers != ['STT', 'Ngày đăng ký cuối cùng', 'Tên quyền']:
        raise VSDCError('Cấu trúc danh mục thực hiện quyền VSDC thay đổi')
    items = []
    for row in root.all('tr'):
        cells = [n for n in row.children if getattr(n, 'tag', None) == 'td']
        if not cells or not cells[0].text().strip().isdigit():
            continue
        if len(cells) != 3:
            raise VSDCError('Dòng danh mục thực hiện quyền VSDC không đủ cột')
        links = cells[2].all('a')
        match = re.fullmatch(r'/(?:vi/)?ad1?/(\d+)', links[0].attrs.get('href', '')) if len(links) == 1 else None
        title = ' '.join(cells[2].text().split())
        if not match or not re.match(re.escape(ticker)+r'\s*:', title):
            raise VSDCError('Danh mục thực hiện quyền VSDC không khớp doanh nghiệp hoặc URL tin')
        try:
            record = datetime.strptime(cells[1].text().strip(), '%d/%m/%Y').date().isoformat()
        except ValueError as error:
            raise VSDCError('Ngày quyền trong danh mục VSDC không xác định') from error
        items.append({'notice_id': match[1], 'title': title, 'record_date': record,
                      'url_path': links[0].attrs['href']})
    return items


def collect(ticker, start_year, end_year, registry, workspace, as_of=None):
    """Làm lại phiên khi nguồn trả trang lỗi tạm thời; không ghép các phiên.

    Mỗi lần vẫn kiểm lại issuer và toàn bộ phân trang. Nếu cả hai phiên đều
    sai, giữ lỗi; không sử dụng dữ liệu lần trước để báo lần thu mới thành công.
    """
    for attempt in range(2):
        try:
            return _collect_once(ticker, start_year, end_year, registry, workspace, as_of)
        except VSDCError as error:
            retryable = any(str(error).startswith(prefix) for prefix in (
                'VSDC transport failed', 'VSDC HTTP 5', 'Trang chứng khoán VSDC không khớp mã',
                'Danh mục VSDC rỗng/lặp trang', 'Phân trang VSDC thay đổi'))
            if attempt or not retryable:
                raise
            time.sleep(1)


def _collect_once(ticker, start_year, end_year, registry, workspace, as_of=None):
    """Không đặt URL notice đích: định danh và mọi tài liệu đều phải được discovery sinh ra."""
    if not re.fullmatch(DIVIDEND_TICKER_PATTERN, ticker) or not MIN_DIVIDEND_YEAR <= start_year <= end_year <= date.today().year:
        raise ValueError('Mã/giai đoạn cổ tức không hợp lệ')
    cutoff = date.fromisoformat(as_of) if as_of else date.today()
    if cutoff > date.today():
        raise ValueError('Ngày chốt không được ở tương lai')
    cfg = registry['vsdc']
    base = cfg['base_url']
    validate_url(base, cfg['hosts'])
    session = Session(cfg['hosts'])
    root = Path(workspace)/'data/raw/vsdc'
    root.mkdir(parents=True, exist_ok=True)
    retrieved = datetime.now(timezone.utc).isoformat()
    provenance = []

    def fetch(url, payload=None):
        raw, final = session.request(url, payload)
        digest = hashlib.sha256(raw).hexdigest()
        path = root/(digest+'.html')
        # Nội dung theo hash là bất biến; retry có thể tải lại nhưng không sửa artefact trước đó.
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise VSDCError('Raw VSDC có hash không khớp')
        if not path.exists():
            path.write_bytes(raw)
        ref = {'provider': 'vsdc', 'url': final, 'sha256': digest, 'path': str(path.relative_to(workspace)),
               'retrieved_at': retrieved, 'request': payload}
        provenance.append(ref)
        return Document(raw).root, ref

    try:
        search, _ = fetch(base+cfg['search_path']+'?'+urlencode({'text': ticker, 'type': 5, 'obj': 0, 'buss': 0}))
        securities = [a for a in search.all('a') if re.fullmatch(r'/(?:vi/)?s-detail/\d+', a.attrs.get('href', ''))
                      and re.match(re.escape(ticker)+r'\s*:', ' '.join(a.text().split()))]
        if len(securities) != 1:
            raise VSDCError('Không xác định duy nhất mã cổ phiếu VSDC')
        security_url = urljoin(base, securities[0].attrs['href'])
        detail, _ = fetch(security_url)
        heading = detail.all(cls='title-category')
        if not heading or not re.match(re.escape(ticker)+r'\s*-', ' '.join(heading[0].text().split())):
            raise VSDCError('Trang chứng khoán VSDC không khớp mã')
        identifier = urlsplit(security_url).path.rsplit('/', 1)[1]
        sections = detail.all(identifier='divlistArticlesTCPH_TCDK')
        if len(sections) != 1:
            raise VSDCError('Thiếu danh mục TCĐK VSDC')
        def read_index(initial, endpoint, kind, parse):
            total = page_numbers(initial, kind)
            if total > cfg['max_pages']:
                raise VSDCError('Danh mục VSDC vượt max_pages; không báo đủ độ phủ')
            found, fingerprints = {}, set()
            for page in range(1, total+1):
                for attempt in range(3):
                    block = initial if page == 1 else fetch(base+endpoint, {
                        'SearchKey': identifier, 'CurrentPage': page, 'RecordOnPage': 10})[0]
                    links = parse(block)
                    fingerprint = tuple(sorted(a['notice_id'] for a in links))
                    if links and fingerprint not in fingerprints:
                        break
                    if page > 1 and attempt < 2:
                        time.sleep(0.25 * (attempt + 1))
                if not links or fingerprint in fingerprints:
                    raise VSDCError(f'Danh mục VSDC rỗng/lặp trang {page}/{total}; chưa đủ độ phủ')
                if len(fingerprint) != len(set(fingerprint)) or any(i in found for i in fingerprint):
                    raise VSDCError('Danh mục VSDC trùng tin giữa các trang; chưa đủ độ phủ')
                fingerprints.add(fingerprint)
                if page_numbers(block, kind) != total:
                    raise VSDCError('Phân trang VSDC thay đổi trong lúc thu')
                found.update((item['notice_id'], item) for item in links)
            return found, total

        discovered, expected = read_index(sections[0], cfg['issuer_news_path'], 'TCDK', article_links)
        rights = None
        candidates = dict(discovered)
        if cfg.get('rights_news_path'):
            rights_sections = detail.all(identifier='divlistArticlesTCPH_THQ')
            if len(rights_sections) != 1:
                raise VSDCError('Thiếu danh mục thực hiện quyền VSDC')
            indexed, pages = read_index(rights_sections[0], cfg['rights_news_path'], 'THQ', lambda block: rights_links(block, ticker))
            additional = [item for key, item in indexed.items() if key not in discovered
                          and item['record_date'] >= f'{start_year-1}-01-01']
            candidates.update((item['notice_id'], item) for item in additional)
            rights = {'complete': True, 'pages_visited': pages, 'expected_pages': pages,
                      'record_count': len(indexed), 'records': list(indexed.values()),
                      'additional_notice_ids': [item['notice_id'] for item in additional], 'mismatches': []}
        notices = []
        for item in candidates.values():
            # Thu mọi tin hiện đại của đúng cổ phiếu, gồm nghị quyết/quyền/đăng ký/sửa/hủy.
            # Mở thêm năm trước để không bỏ thông báo tạm ứng; không suy profit_year từ ngày này.
            if item['notice_id'] in discovered and not item.get('catalog_date'):
                raise VSDCError('Ngày trong danh mục chưa xác minh; không bỏ tài liệu theo phỏng đoán')
            if item.get('catalog_date') and not f'{start_year-1}-01-01' <= item['catalog_date'] <= cutoff.isoformat():
                continue
            document, source = fetch(base+item['url_path'])
            from backend.extraction.dividends import parse_notice
            notice = parse_notice(document, ticker)
            if notice['published_date'] and notice['published_date'] > cutoff.isoformat():
                continue
            # Sửa/hủy không có năm cần được giữ để resolver kiểm quan hệ với bản gốc.
            if notice['published_date'] and notice['published_date'] < f'{start_year-1}-01-01':
                continue
            notices.append({**notice, 'notice_id': item['notice_id'], 'source': source})
        from backend.extraction import dividends as notice_parser
        from backend.dividends.sources import dividend_source_policy
        if rights:
            rights['mismatches'] = notice_parser.rights_index_differences(rights, notices)
        output = {'ticker': ticker, 'start_year': start_year, 'end_year': end_year, 'as_of': cutoff.isoformat(),
                  'retrieved_at': retrieved, 'security_url': security_url, 'catalog_complete': True,
                  'expected_pages': expected, 'pages_visited': expected, 'catalog_count': len(discovered),
                  'catalog': list(discovered.values()), 'notices': notices, 'provenance': provenance,
                  'source_capabilities': notice_parser.SOURCE_CAPABILITIES,
                  'data_source_policy': dividend_source_policy(),
                  'collector_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  'parser_sha256': notice_parser.parser_fingerprint()}
        from backend.extraction.market_events import prepare_market_dates
        prepare_market_dates(output)
        if rights is not None:
            output['rights_index'] = rights
        destination = Path(workspace)/'data/processed/dividends'/ticker
        destination.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(json.dumps(output, sort_keys=True).encode()).hexdigest()
        (destination/(digest+'.json')).write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding='utf-8')
        return output
    finally:
        session.close()
