"""Exercise urllib redirects/cookies and bounded reads without external network."""
from email.message import Message
from io import BytesIO
from urllib.request import HTTPSHandler, build_opener, HTTPCookieProcessor
from urllib.response import addinfourl

import pytest

from backend.collection.transport import PublicSession, NoRedirect
from backend.collection.models import CollectionError


def session_with_responses(responses, max_bytes=1000):
    calls = []
    class Source(HTTPSHandler):
        def https_open(self, request):
            calls.append(request)
            status, fields, body = responses.pop(0)
            headers = Message()
            for key, value in fields.items():
                headers[key] = value
            response = addinfourl(BytesIO(body), headers, request.full_url, status)
            response.msg = 'Synthetic response'
            return response
    session = PublicSession(['source.invalid'], max_bytes=max_bytes)
    session.opener = build_opener(Source(), HTTPCookieProcessor(session.cookies), NoRedirect())
    return session, calls


def test_cookie_and_search_token_are_carried_without_files_or_subprocess():
    session, calls = session_with_responses([
        (200, {'Content-Type': 'text/html', 'Set-Cookie': 'session=synthetic; Path=/; Secure'},
         b'<meta name="__VPToken" content="synthetic-token">'),
        (200, {'Content-Type': 'application/json'}, b'{"ok":true}'),
    ])
    session.request('https://source.invalid/start')
    raw, url = session.request('https://source.invalid/search', {'query': 'SYN'})
    assert raw == b'{"ok":true}' and url.endswith('/search')
    assert calls[1].get_header('Cookie') == 'session=synthetic'
    assert calls[1].get_header('__vptoken') == 'synthetic-token'
    assert calls[1].data == b'{"query": "SYN"}'
    session.close()
    assert not list(session.cookies)
    with pytest.raises(ValueError, match='đã đóng'):
        session.request('https://source.invalid')


@pytest.mark.parametrize('destination', ['https://other.invalid/report', 'http://source.invalid/report'])
def test_redirect_is_validated_before_requesting_destination(destination):
    session, calls = session_with_responses([(302, {'Location': destination}, b'')])
    with pytest.raises(CollectionError):
        session.request('https://source.invalid')
    assert len(calls) == 1


def test_same_host_redirect_preserves_cookies_and_resolves_relative_location():
    session, calls = session_with_responses([
        (302, {'Location': '/next', 'Set-Cookie': 'id=1; Path=/'}, b''),
        (200, {'Content-Type': 'text/html'}, b'hello'),
    ])
    assert session.request('https://source.invalid/start') == (b'hello', 'https://source.invalid/next')
    assert calls[1].get_header('Cookie') == 'id=1'


@pytest.mark.parametrize('status,headers,body,message', [
    (200, {'Content-Type': 'text/html', 'Content-Length': '1'}, b'12345', 'dung lượng'),
    (200, {'Content-Type': 'application/octet-stream'}, b'123', 'HTML/JSON'),
    (200, {'Content-Type': 'text/html', 'Content-Encoding': 'gzip'}, b'123', 'encoding'),
    (503, {}, b'sensitive response', 'HTTP 503'),
    (302, {}, b'', 'Location'),
])
def test_unusable_response_fails_explicitly(status, headers, body, message):
    session, _ = session_with_responses([(status, headers, body)], max_bytes=4)
    with pytest.raises(ValueError, match=message):
        session.request('https://source.invalid')


def test_redirect_loop_is_bounded():
    session, calls = session_with_responses([(302, {'Location': '/'}, b'')] * 5)
    with pytest.raises(ValueError, match='redirect quá giới hạn'):
        session.request('https://source.invalid')
    assert len(calls) == 5
