"""Hợp đồng nguồn dùng chung theo mã, với phản hồi HTML giả lập có thể tái hiện."""
import hashlib

import pytest

from backend.collection import vsdc


@pytest.mark.parametrize('ticker', ['VNM', 'HPG', 'FPT', 'PNJ', 'BID', 'NEW1'])
@pytest.mark.parametrize('rights_enabled', [False, True])
def test_discovery_and_parsing_need_no_company_registry_entry(monkeypatch, tmp_path, ticker, rights_enabled):
    calls = []

    class Session:
        def __init__(self, hosts): self.closed = False
        def close(self): self.closed = True
        def request(self, url, payload=None):
            calls.append((url, payload))
            if '/search?' in url:
                assert f'text={ticker}' in url
                body = f'<a href="/vi/s-detail/123">{ticker}: Công ty giả định</a>'
            elif '/s-detail/' in url:
                body = f'''<h3 class="title-category">{ticker} - Công ty giả định</h3>
                <div id="divlistArticlesTCPH_TCDK"><button onclick="changePage_TCDK(1)">1</button>
                <li><span class="time-news">01/06/2026</span><a href="/vi/ad/456">{ticker}: cổ tức</a></li></div>'''
                if rights_enabled:
                    body += '<div id="divlistArticlesTCPH_THQ">'+rights_table(ticker, [('456', '20/06/2026')], 2)+'</div>'
            elif '/isuisser-thq/search' in url:
                assert payload['CurrentPage'] == 2
                body = rights_table(ticker, [('457', '21/06/2026')], 2)
            elif '/ad/' in url:
                record_date = '21/06/2026' if url.endswith('/457') else '20/06/2026'
                body = f'''<h3 class="title-category">{ticker}: Trả cổ tức năm 2025 bằng tiền</h3>
                <div class="time-newstcph">Cập nhật ngày 01/06/2026</div>
                <div class="content-category"><div class="row"><div class="item-info">Mã chứng khoán:</div>
                <div class="item-info">{ticker}</div></div><p>Mệnh giá: 10.000 đồng</p>
                <p>Ngày đăng ký cuối cùng: {record_date}</p><p>01 cổ phiếu được nhận 1.250 đồng</p>
                <p>Ngày thanh toán: 15/07/2026</p></div>'''
            else:
                raise AssertionError('Unexpected discovery request')
            return body.encode(), url

    monkeypatch.setattr(vsdc, 'Session', Session)
    registry = {'vsdc': {'base_url': 'https://vsdc.vn', 'hosts': ['vsdc.vn'],
                         'search_path': '/vi/search', 'issuer_news_path': '/isuisser-tcdk/search', 'max_pages': 60}}
    if rights_enabled:
        registry['vsdc']['rights_news_path'] = '/isuisser-thq/search'
    output = vsdc.collect(ticker, 2024, 2025, registry, tmp_path, as_of='2026-10-19')
    assert len(calls) == (5 if rights_enabled else 3) and output['ticker'] == ticker
    assert output['catalog_complete'] is True and output['pages_visited'] == 1
    n = output['notices'][0]
    assert n['ticker'] == ticker and n['components'][0]['dps_vnd'] == '1250'
    assert n['components'][0]['profit_year'] == 2025
    if rights_enabled:
        assert output['rights_index']['pages_visited'] == output['rights_index']['expected_pages'] == 2
        assert output['rights_index']['record_count'] == 2
        assert output['rights_index']['additional_notice_ids'] == ['457']
        assert output['rights_index']['mismatches'] == []
        assert [n['notice_id'] for n in output['notices']] == ['456', '457']
        assert output['notices'][1]['published_date'] == '2026-06-01'
        assert output['notices'][1]['record_date'] == '2026-06-21'
    for ref in output['provenance']:
        assert hashlib.sha256((tmp_path/ref['path']).read_bytes()).hexdigest() == ref['sha256']


def rights_table(ticker, rows, pages=1):
    body = '<table><tr><th>STT</th><th>Ngày đăng ký cuối cùng</th><th>Tên quyền</th></tr>'
    for i, (identifier, when) in enumerate(rows, 1):
        body += f'<tr><td>{i}</td><td>{when}</td><td><a href="/vi/ad/{identifier}">{ticker}: Trả cổ tức bằng tiền</a></td></tr>'
    return body + f'</table><button onclick="changePage_THQ({pages})">{pages}</button>'


@pytest.mark.parametrize('defect', ['foreign_ticker', 'invalid_date', 'changed_columns', 'unrecognized_url'])
def test_rights_index_unknown_rows_fail_instead_of_claiming_full_coverage(defect):
    from backend.collection.html import Document
    raw = rights_table('SYN', [('456', '20/06/2026')])
    if defect == 'foreign_ticker': raw = raw.replace('SYN:', 'OTHER:')
    if defect == 'invalid_date': raw = raw.replace('20/06/2026', '31/02/2026')
    if defect == 'changed_columns': raw = raw.replace('Ngày đăng ký cuối cùng', 'Ngày khác')
    if defect == 'unrecognized_url': raw = raw.replace('/vi/ad/456', '/unknown/456')
    with pytest.raises(vsdc.VSDCError): vsdc.rights_links(Document(raw).root, 'SYN')
