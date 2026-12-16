"""Kiểm chứng công cụ chạy lại luồng và bộ diagram; không duyệt dữ liệu thật."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
from urllib.error import HTTPError
from xml.etree import ElementTree as ET

import pytest
from backend.storage.models import Base

ROOT = Path(__file__).resolve().parents[2]


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT/'scripts'/f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_coverage_audit_separates_latest_and_approved_within_selected_period():
    from copy import deepcopy
    module = load_script('check_data_coverage')
    base = {'ticker': 'NEW9', 'scope': 'consolidated', 'pipeline': 'ssc_html_statements_v1', 'fiscal_year': 2031}
    reports = [{**base, 'run_id': 1, 'created_at': '2032-01-01', 'dataset_approved': True},
               {**base, 'run_id': 2, 'created_at': '2032-02-01', 'dataset_approved': False},
               {**base, 'fiscal_year': 2030, 'run_id': 3, 'created_at': '2032-01-01', 'dataset_approved': True}]
    collections = [{'ticker': 'NEW9', 'id': 4, 'review_status': 'approved', 'start_year': 2031, 'end_year': 2031},
                   {'ticker': 'NEW9', 'id': 5, 'review_status': 'pending_review', 'start_year': 2031, 'end_year': 2031}]
    before = deepcopy((reports, collections))
    latest, ledger = module.selection(reports, collections, 'NEW9')
    approved, approved_ledger = module.selection(reports, collections, 'NEW9', True)
    assert [r['run_id'] for r in latest] == [2] and ledger['id'] == 5
    assert [r['run_id'] for r in approved] == [1] and approved_ledger['id'] == 4
    assert (reports, collections) == before


class Response(io.BytesIO):
    status = 200


def test_http_check_preserves_binary_hash_and_real_request(tmp_path, monkeypatch):
    module = load_script('verify_company_workflow')
    calls = []
    def request(value, **kwargs):
        calls.append(value)
        return Response(b'%PDF-synthetic')
    monkeypatch.setattr(module, 'urlopen', request)
    check = module.WorkflowCheck('http://example.invalid/api', tmp_path/'run')
    raw = check.request('UC2', 'GET', '/reports/1/source', binary=True)
    trace = json.loads((check.output/'trace.json').read_text())
    assert trace[0]['response']['sha256'] == hashlib.sha256(raw).hexdigest()
    assert trace[0]['response']['bytes'] == len(raw)
    assert calls[0].method == 'GET' and calls[0].full_url.endswith('/api/reports/1/source')


def test_http_failure_keeps_trace_and_does_not_mark_success(tmp_path, monkeypatch):
    module = load_script('verify_company_workflow')
    def failed(request, **kwargs):
        raise HTTPError(request.full_url, 409, 'Conflict', {}, io.BytesIO(b'{"detail":"revision changed"}'))
    monkeypatch.setattr(module, 'urlopen', failed)
    check = module.WorkflowCheck('http://example.invalid/api', tmp_path/'run')
    with pytest.raises(ValueError, match='HTTP 409'):
        check.request('UC5', 'POST', '/dividend-analyses', {'expected_snapshot':'old'}, expected=201)
    trace = json.loads((check.output/'trace.json').read_text())
    assert trace[0]['status'] == 409 and trace[0]['response']['detail'] == 'revision changed'
    assert not (check.output/'verification.json').exists()


def test_malformed_response_is_kept_before_failure(tmp_path, monkeypatch):
    module = load_script('verify_company_workflow')
    monkeypatch.setattr(module, 'urlopen', lambda *a, **k: Response(b'<html>upstream failure</html>'))
    check = module.WorkflowCheck('http://example.invalid/api', tmp_path/'run')
    with pytest.raises(ValueError, match='không trả JSON'):
        check.request('UC2', 'GET', '/reports')
    trace = json.loads((check.output/'trace.json').read_text())
    assert 'upstream failure' in trace[0]['response']['non_json_body']


@pytest.mark.parametrize('change', ['unapproved','other_issuer','pdf'])
def test_workflow_never_proceeds_with_unapproved_or_wrong_primary_source(change):
    module = load_script('verify_company_workflow')
    report = {'ticker':'SYN', 'scope':'consolidated', 'pipeline':'ssc_html_statements_v1', 'dataset_approved':True}
    if change == 'unapproved': report['dataset_approved'] = False
    elif change == 'other_issuer': report['ticker'] = 'OTHER'
    else: report['pipeline'] = 'pdf_financial_statements_v1'
    class Check:
        def request(self, uc, method, path, *args, **kwargs):
            assert method == 'GET'
            return {'reports':[]} if path=='/reports' else report
    with pytest.raises(ValueError, match='SSC đã duyệt'):
        module.verify(Check(), ticker='SYN', report_ids=[1], collection_id=1,
                      peer_ticker='OTHER', comparison_year=2025, save_analysis=True)


def test_erd_is_derived_from_real_orm_foreign_keys_and_constraints(tmp_path):
    module = load_script('render_system_diagrams')
    target = tmp_path/'schema.puml'
    result = module.generate_erd(target)
    text = target.read_text()
    assert result['tables'] == len(Base.metadata.tables)
    assert result['foreign_keys'] == sum(len(t.foreign_keys) for t in Base.metadata.tables.values())
    for table in Base.metadata.tables.values():
        assert f'entity "{table.name}"' in text
        for fk in table.foreign_keys:
            assert f'T_{fk.column.table.name} ||--o{{ T_{table.name} : {fk.parent.name}' in text
    assert '(ticker, fiscal_year, scope)' in text
    assert 'Không có FK từ JSONB' in text


def test_render_failure_preserves_previous_deliverable(tmp_path, monkeypatch):
    module = load_script('render_system_diagrams')
    source = tmp_path/'source'; source.mkdir()
    output = tmp_path/'build'; output.mkdir()
    (output/'index.html').write_text('previous verified bundle')
    def failed(source, stage, *args):
        stage.mkdir(); (stage/'one.svg').write_text('partial render')
        raise RuntimeError('Synthetic renderer failure')
    monkeypatch.setattr(module, '_render_bundle', failed)
    with pytest.raises(RuntimeError): module.render(source, output, tmp_path/'jar', tmp_path/'verification')
    assert (output/'index.html').read_text() == 'previous verified bundle'
    assert not (output/'one.svg').exists()
    assert not list(tmp_path.glob('diagram-render-*'))


def test_render_success_replaces_bundle_as_a_unit(tmp_path, monkeypatch):
    module = load_script('render_system_diagrams')
    source = tmp_path/'source'; source.mkdir()
    output = tmp_path/'build'; output.mkdir()
    (output/'old.svg').write_text('old')
    def success(source, stage, *args):
        stage.mkdir(); (stage/'index.html').write_text('new verified bundle')
        return {'output':str(stage), 'diagrams':8}
    monkeypatch.setattr(module, '_render_bundle', success)
    result = module.render(source, output, tmp_path/'jar', tmp_path/'verification')
    assert result['output'] == str(output.resolve())
    assert (output/'index.html').read_text() == 'new verified bundle'
    assert not (output/'old.svg').exists()
