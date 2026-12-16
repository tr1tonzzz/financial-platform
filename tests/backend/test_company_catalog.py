"""Nhóm tham khảo không mở quyền dùng số chưa duyệt hoặc chọn doanh nghiệp thay người dùng."""
from copy import deepcopy

from fastapi.testclient import TestClient
import pytest

from backend.company_catalog import comparison_groups, selected_group
from backend.analytics import analyze_reports
from backend.api.app import create_app
from test_analytics import report
from test_dividend_history import pg


def registry():
    return {'sources': {'SYN': {}, 'OTHER': {}, 'MISSING': {}}, 'comparison_groups': [
        {'id': 'sector', 'label': 'Nhóm tổng hợp', 'tickers': ['SYN', 'OTHER', 'MISSING'],
         'note': 'Nhóm tham khảo do cấu hình xác định, không phải chuẩn ngành.'}]}


def test_group_validation_and_copy_do_not_modify_registry():
    config = registry()
    groups = comparison_groups(config)
    group = selected_group(groups, 'sector')
    group['tickers'].clear()
    assert groups == config['comparison_groups']
    with pytest.raises(ValueError): selected_group(groups, 'unknown')


@pytest.mark.parametrize('change', ['duplicate_group', 'duplicate_ticker', 'unregistered', 'empty_note'])
def test_ambiguous_or_unregistered_groups_are_rejected(change):
    config = registry()
    group = config['comparison_groups'][0]
    if change == 'duplicate_group': config['comparison_groups'].append(deepcopy(group))
    elif change == 'duplicate_ticker': group['tickers'].append('SYN')
    elif change == 'unregistered': group['tickers'].append('NEW')
    else: group['note'] = ''
    with pytest.raises(ValueError): comparison_groups(config)


def test_comparison_snapshot_retains_reference_group_and_explicit_selected_members():
    group = comparison_groups(registry())[0]
    reports = [report('SYN'), report('OTHER', run=2)]
    before = deepcopy(reports)
    actual = analyze_reports(reports, kind='comparison', baseline='SYN', comparison_group=group)
    assert actual['comparison_group']['selected_tickers'] == ['OTHER', 'SYN']
    assert len(actual['series']) == 2 and reports == before
    assert actual['comparisons'][0]['items']['cfo']['sample_total'] == 2
    changed = analyze_reports(reports, kind='comparison', baseline='SYN', comparison_group={**group, 'note': 'Ghi chú mới'})
    assert changed['snapshot_id'] != actual['snapshot_id']
    with pytest.raises(ValueError, match='không thuộc nhóm'):
        analyze_reports(reports, kind='comparison', baseline='SYN', comparison_group={**group, 'tickers': ['SYN']})
    with pytest.raises(ValueError):
        analyze_reports([reports[0]], comparison_group=group)


def test_catalog_distinguishes_registered_members_from_data_actually_in_store():
    class Reader:
        comparison_groups = comparison_groups(registry())
        def reports(self):
            return [{'ticker': 'SYN', 'scope': 'consolidated'}, {'ticker': 'OTHER', 'scope': 'separate'}]
    with TestClient(create_app(None, Reader())) as client:
        catalog = client.get('/api/comparison-groups').json()
        from backend.analytics import MAX_COMPARISON_COMPANIES
        assert catalog['max_companies'] == MAX_COMPARISON_COMPANIES
        group = catalog['groups'][0]
        assert group['available_tickers'] == ['SYN']
        assert group['missing_tickers'] == ['OTHER', 'MISSING']


@pytest.mark.raw_auth
def test_operator_edits_catalog_and_investor_reads_current_comparison_groups(pg, tmp_path):
    import json
    from types import SimpleNamespace
    from backend.api.service import ReportReader

    registry_path = tmp_path / 'sources.json'
    registry_path.write_text(json.dumps(registry()), encoding='utf-8')
    app = create_app(SimpleNamespace(source_registry=registry_path),
                     ReportReader(pg, tmp_path, comparison_groups(registry())))

    def login(client, username, password):
        response = client.post('/api/auth/login', json={'username': username, 'password': password})
        assert response.status_code == 200
        return {'x-csrf-token': response.json()['csrf_token']}

    with TestClient(app) as client:
        headers = login(client, 'test-operator', 'test-operator-password-long')
        initial = client.get('/api/industry-catalog').json()
        assert initial['revision'] == 0 and initial['groups'][0]['id'] == 'sector'
        groups = [{'id': 'steel', 'label': 'Thép', 'note': 'Nhóm tham khảo', 'tickers': ['SYN']}]
        update = {'expected_revision': 0, 'groups': groups}
        assert client.post('/api/industry-catalog', headers=headers, json=update).json()['revision'] == 1
        assert client.post('/api/industry-catalog', headers=headers, json=update).status_code == 409
        assert client.get('/api/comparison-groups').json()['groups'][0]['id'] == 'steel'
        assert client.post('/api/industry-catalog', headers=headers,
                           json={'expected_revision': 1, 'groups': []}).status_code == 200

    with TestClient(app) as client:
        headers = login(client, 'test-investor-a', 'test-investor-password-long-a')
        assert client.get('/api/comparison-groups').json()['groups'] == []
        assert client.get('/api/industry-catalog').status_code == 403
        assert client.post('/api/industry-catalog', headers=headers, json=update).status_code == 403
