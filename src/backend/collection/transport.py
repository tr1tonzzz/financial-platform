"""HTTPS nguồn công khai: kiểm host, redirect, cookie và dung lượng bằng thư viện chuẩn."""
from urllib.parse import urlsplit
from urllib.parse import urljoin
import json
from http.client import HTTPException
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPCookieProcessor, HTTPRedirectHandler, HTTPSHandler
import ssl
import certifi
from .models import CollectionError
from .html import Document


# Chỉ cho truy cập HTTPS thuộc hostname đã đăng ký và không kèm thông tin đăng nhập trong URL.
def validate_url(url, hosts):
    p = urlsplit(url)
    if p.scheme != 'https' or p.hostname not in hosts or p.username or p.password or p.port not in [None, 443]:
        raise CollectionError('unregistered_source_url', 'URL nằm ngoài nguồn HTTPS đã đăng ký')


class NoRedirect(HTTPRedirectHandler):
    """Return redirects to the caller so every destination is validated before I/O."""
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


class PublicSession:
    """Bounded HTTPS with an in-memory cookie jar; no browser or external executable."""
    def __init__(self, hosts, max_bytes=8_000_000, *, label='HTTP', error_type=ValueError):
        self.hosts, self.max_bytes = hosts, max_bytes
        self.label, self.error_type = label, error_type
        self.cookies = CookieJar()
        # Preserve system/enterprise trust and add maintained public roots for bundled Python.
        context = ssl.create_default_context()
        context.load_verify_locations(certifi.where())
        self.opener = build_opener(HTTPCookieProcessor(self.cookies), NoRedirect(), HTTPSHandler(context=context))
        self.token = None
        self.closed = False

    def close(self):
        self.cookies.clear()
        self.token = None
        self.closed = True

    def request(self, url, payload=None, *, content_types=('text/html', 'application/json'),
                request_headers=None, search_token=True):
        if self.closed:
            raise self.error_type(f'{self.label} session đã đóng')
        headers = {'Accept': ', '.join(content_types), 'Accept-Encoding': 'identity',
                   'User-Agent': 'FinancialDataPlatform/0.1'}
        headers.update(request_headers or {})
        data = None
        if payload is not None:
            if search_token and not self.token:
                raise self.error_type(f'Thiếu token phiên tìm kiếm {self.label}')
            headers['Content-Type'] = 'application/json;charset=utf-8'
            if search_token:
                headers['__VPToken'] = self.token
            data = json.dumps(payload).encode('utf-8')
        for _ in range(5):
            validate_url(url, self.hosts)
            request = Request(url, data=data, headers=headers)
            try:
                try:
                    response = self.opener.open(request, timeout=30)
                except HTTPError as error:
                    if error.code not in {301, 302, 303, 307, 308}:
                        error.close()
                        raise self.error_type(f'{self.label} HTTP {error.code}') from error
                    response = error
                with response:
                    status = response.code
                    if status in {301, 302, 303, 307, 308}:
                        location = response.headers.get('Location')
                        if not location:
                            raise self.error_type(f'{self.label} redirect thiếu Location')
                        destination = urljoin(url, location)
                        validate_url(destination, self.hosts)
                        # Never forward a source-specific search token/body to another host.
                        if (data is not None or request_headers) and urlsplit(destination).hostname != urlsplit(url).hostname:
                            raise self.error_type(f'{self.label} POST redirect khác hostname')
                        if status == 303 or (status in {301, 302} and data is not None):
                            data = None
                            headers = {k: v for k, v in headers.items() if k not in {'Content-Type', '__VPToken'}}
                        url = destination
                        continue
                    if status != 200:
                        raise self.error_type(f'{self.label} HTTP {status}')
                    content_type = response.headers.get_content_type()
                    if content_type not in content_types:
                        raise self.error_type(f'{self.label} không trả nội dung HTML/JSON')
                    if response.headers.get('Content-Encoding', 'identity').lower() != 'identity':
                        raise self.error_type(f'{self.label} content encoding chưa hỗ trợ')
                    # Read at most limit+1 even when Content-Length is absent or dishonest.
                    raw = response.read(self.max_bytes + 1)
                    if len(raw) > self.max_bytes:
                        raise self.error_type(f'{self.label} response vượt dung lượng cho phép')
                    if content_type == 'text/html':
                        metas = Document(raw).root.all('meta')
                        self.token = next((m.attrs.get('content') for m in metas
                                           if m.attrs.get('name') == '__VPToken'), self.token)
                    return raw, url
            except (URLError, OSError, HTTPException, UnicodeError) as error:
                # Avoid copying URLs, cookies or response contents into transport error messages.
                raise self.error_type(f'{self.label} transport failed: {type(error).__name__}') from error
        raise self.error_type(f'{self.label} redirect quá giới hạn')
