"""Lưu/mở/xóa nhận định phân tích trên PostgreSQL tạm; kết quả phân tích là dữ liệu tổng hợp."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.storage.models import SavedAnalysis
from backend.storage.saved_analyses import current_status
from test_dividend_history import pg  # noqa: F401  (fixture)


def payload(snapshot='a', kind='analysis', tickers=('AAA',), formula='v3'):
    return {'kind': kind, 'mode': 'approved', 'baseline': tickers[0] if kind == 'comparison' else None,
            'snapshot_id': snapshot * 64, 'formula_version': formula, 'years': [2024, 2025],
            'series': [{'ticker': t, 'points': [{'year': 2025, 'run_id': 1}]} for t in tickers]}


class Reader:
    """Thay ReportReader: trả kết quả cố định theo `current`, ghi lại lựa chọn được tính lại."""

    def __init__(self, sessions, tmp_path):
        self.sessions, self.workspace, self.current, self.calls = sessions, tmp_path, payload(), []

    def analyze(self, **selection):
        self.calls.append(selection)
        if self.current is None:
            raise LookupError('Bản dữ liệu đã bị xóa')
        return self.current


@pytest.fixture
def client(pg, tmp_path):
    reader = Reader(pg, tmp_path)
    with TestClient(create_app(SimpleNamespace(), reader)) as c:
        c.reader = reader
        yield c


def save(client, note='Biên gộp giảm, cần đọc thuyết minh giá vốn', snapshot='a'):
    return client.post('/api/analyses', json={
        'selection': {'run_ids': [1], 'mode': 'approved', 'kind': 'analysis'},
        'expected_snapshot': snapshot * 64, 'note': note})


def test_save_recomputes_and_rejects_stale_or_empty_notes(client):
    assert save(client, snapshot='b').status_code == 409
    assert save(client, note='   ').status_code == 422
    created = save(client)
    assert created.status_code == 201
    body = created.json()
    assert body['tickers'] == ['AAA'] and body['years'] == [2024, 2025]
    recomputed = client.reader.calls[-1]
    assert recomputed['run_ids'] == [1] and recomputed['kind'] == 'analysis' and recomputed['mode'] == 'approved'


def test_dividend_kind_is_refused_here(client):
    response = client.post('/api/analyses', json={
        'selection': {'run_ids': [1], 'kind': 'dividend'}, 'expected_snapshot': 'a' * 64, 'note': 'x'})
    assert response.status_code == 422


def test_reopen_reports_unchanged_changed_and_unavailable(client):
    identifier = save(client).json()['id']
    opened = client.get(f'/api/analyses/{identifier}').json()
    assert opened['current'] == {'status': 'unchanged', 'reason': None}
    assert opened['analysis']['snapshot_id'] == 'a' * 64 and opened['note'].startswith('Biên gộp')
    # Cột json giữ thứ tự khóa: bảng mở lại hiện hàng chỉ tiêu đúng thứ tự lúc lưu.
    assert list(opened['analysis']) == list(payload())
    client.reader.current = payload('c')
    assert client.get(f'/api/analyses/{identifier}').json()['current']['reason'] == 'data_changed'
    client.reader.current = payload('c', formula='v4')
    assert client.get(f'/api/analyses/{identifier}').json()['current']['reason'] == 'formula_changed'
    client.reader.current = None
    reopened = client.get(f'/api/analyses/{identifier}').json()
    assert reopened['current']['status'] == 'unavailable' and reopened['analysis']['snapshot_id'] == 'a' * 64
    download = client.get(f'/api/analyses/{identifier}?download=true')
    assert 'attachment' in download.headers['content-disposition']


def test_list_is_per_ticker_and_owner_and_delete_checks_snapshot(client, pg):
    identifier = save(client).json()['id']
    with pg.begin() as db:
        row = SavedAnalysis(owner_username='test-investor-a', kind='comparison', tickers=['AAA', 'BBB'],
                            selection={}, snapshot_id='d' * 64, payload=payload('d', 'comparison', ('AAA', 'BBB')),
                            note='Ghi chú riêng của tài khoản khác')
        db.add(row)
        db.flush()
        foreign = row.id
    listed = client.get('/api/analyses?ticker=aaa').json()['analyses']
    assert [entry['id'] for entry in listed] == [identifier]
    assert client.get('/api/analyses?ticker=BBB').json()['analyses'] == []
    assert client.get(f'/api/analyses/{foreign}').status_code == 404
    assert client.request('DELETE', f'/api/analyses/{foreign}', json={'expected_snapshot': 'd' * 64}).status_code == 404
    assert client.request('DELETE', f'/api/analyses/{identifier}',
                          json={'expected_snapshot': 'b' * 64}).status_code == 409
    assert client.request('DELETE', f'/api/analyses/{identifier}',
                          json={'expected_snapshot': 'a' * 64}).json() == {'deleted_id': identifier}
    assert client.get('/api/analyses?ticker=AAA').json()['analyses'] == []


def test_current_status_without_recompute_is_unavailable():
    assert current_status(payload(), None)['status'] == 'unavailable'
