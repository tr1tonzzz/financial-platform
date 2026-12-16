"""Thu theo nhóm so sánh giữ kết quả thành công khi một nguồn khác lỗi."""
import json
from types import SimpleNamespace

from backend.collection.batch import collect_groups
from backend.collection.models import CollectionError


def test_group_collection_keeps_successful_targets_when_another_source_fails(tmp_path, monkeypatch):
    from backend.collection import batch
    reg = {'sources': {'SYN': {}, 'OTHER': {}}, 'comparison_groups': [
        {'id': 'sample', 'label': 'Nhóm tổng hợp', 'tickers': ['SYN', 'OTHER'], 'note': 'Giả định kiểm thử.'}]}
    calls = []
    def collect(target, registry, workspace):
        calls.append(target.ticker)
        if target.ticker == 'SYN': raise CollectionError('report_not_found', 'synthetic missing source')
        return tmp_path/'runtime/processing/other'
    monkeypatch.setattr(batch, 'collect_ssc', collect)
    result = collect_groups(SimpleNamespace(workspace=tmp_path), reg, ['sample', 'sample'], 2025, collect_only=True)
    assert calls == ['SYN', 'OTHER'] and not result['completed']
    assert result['results'][0]['reason'] == 'report_not_found'
    assert result['results'][1]['status'] == 'collected_pending_processing'
    saved = json.loads(open(result['observation_path']).read())
    assert saved['results'] == result['results'] and saved['finished_at']


