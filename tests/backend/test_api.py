"""Web boundary checks: exact money, missing values, source containment and read-only routes."""
import csv
import hashlib
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from backend.api.app import create_app
from backend.api.service import ReportReader, export_csv, verified_file
from backend.settings import load_settings
from backend.storage.database import Database


def report_fixture():
    return {'ticker': 'SYNTHETIC', 'fiscal_year': 2025, 'scope': 'consolidated', 'run_id': 1, 'sha256': 'a' * 64,
            'source': {'url': 'https://example.invalid'}, 'metrics': [
                {'metric_code': 'net_income_total', 'label': '=UNTRUSTED()', 'value': '-123456789012345678901',
                 'unit': 'VND', 'status': 'pending_review', 'reason': None,
                 'evidence': {'period_kind': 'duration', 'evidence': {'raw_value': '(123)', 'raw_unit': 'VND'}}},
                {'metric_code': 'cfo', 'label': 'CFO', 'value': None, 'unit': 'VND', 'status': 'missing_or_ambiguous',
                 'reason': 'ambiguous', 'evidence': {}}]}


def test_csv_exact_negative_null_and_status():
    rows = list(csv.DictReader(StringIO(export_csv(report_fixture()).lstrip('\ufeff'))))
    assert rows[0]['value'] == '-123456789012345678901'
    assert rows[0]['status'] == 'pending_review' and rows[0]['label'] == "'=UNTRUSTED()"
    assert rows[1]['value'] == '' and rows[1]['reason'] == 'ambiguous'


def test_summary_never_assumes_six_metrics_are_a_complete_target(monkeypatch):
    from backend.api import service
    from datetime import datetime, timezone
    monkeypatch.setattr(service, 'RULES', {f'metric_{i}': {} for i in range(8)})
    doc = SimpleNamespace(id=1, ticker='NEW9', fiscal_year=2031, scope='consolidated')
    version = SimpleNamespace(id=1, sha256='a'*64, source={})
    run = SimpleNamespace(id=1, pipeline='ssc_html_statements_v1', created_at=datetime.now(timezone.utc), provenance={})
    partial = ReportReader.summary(doc, version, run, {'approved': 6})
    assert partial['counts']['total'] == 8 and partial['review_status'] == 'partially_reviewed'
    assert ReportReader.summary(doc, version, run, {'approved': 8})['review_status'] == 'approved'


def test_collection_options_expose_distinct_source_constraints():
    from backend.collection.models import ReportTarget
    with TestClient(create_app(SimpleNamespace(), SimpleNamespace())) as client:
        options = client.get('/api/collection-options').json()['kinds']
    financial, dividend = options['financial'], options['dividend']
    # API phải cho phép một mã bắt đầu bằng số / năm cũ mà ReportTarget
    # thật sự nhận, trong khi VSDC có hợp đồng khác; không dùng một rule UI.
    ReportTarget('9SYN', financial['year_min'])
    import re
    assert re.fullmatch(financial['ticker_pattern'], '9SYN')
    assert not re.fullmatch(dividend['ticker_pattern'], '9SYN')
    assert not re.fullmatch(dividend['ticker_pattern'], 'A')
    assert financial['year_min'] < dividend['year_min'] <= dividend['year_max']


def test_source_hash_traversal_symlink_and_missing(tmp_path):
    raw = tmp_path / 'raw'
    raw.mkdir()
    pdf = raw / 'source.pdf'
    content = b'%PDF-synthetic-fixture'
    pdf.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    assert verified_file(pdf, raw, digest) == pdf
    with pytest.raises(ValueError, match='Hash'):
        verified_file(pdf, raw, 'b' * 64)
    outside = tmp_path / 'outside.pdf'
    outside.write_bytes(content)
    link = raw / 'link.pdf'
    link.symlink_to(outside)
    for path in [outside, link, raw/'missing.pdf']:
        with pytest.raises(LookupError):
            verified_file(path, raw, digest)


def test_routes_not_found_validation_and_read_only():
    class Reader:
        def reports(self): return []
        def report(self, run_id): raise LookupError('Không tìm thấy lượt xử lý.')
    with TestClient(create_app(SimpleNamespace(), Reader())) as client:
        assert client.get('/api/reports').json() == {'reports': []}
        assert client.get('/api/reports/99').status_code == 404
        assert client.get('/api/reports/0').status_code == 422
        # Undeclared method/route pairs are denied before route dispatch.
        assert client.post('/api/reports').status_code == 403


def test_database_error_does_not_expose_credentials():
    class Reader:
        def reports(self): raise OperationalError('secret-connection-url', {}, RuntimeError('secret'))
    with TestClient(create_app(SimpleNamespace(), Reader())) as client:
        response = client.get('/api/reports')
        assert response.status_code == 503
        assert 'secret' not in response.text


def test_changed_source_returns_conflict():
    class Reader:
        def source_file(self, run_id, attachment=False): raise ValueError('Hash không khớp')
    with TestClient(create_app(SimpleNamespace(), Reader())) as client:
        assert client.get('/api/reports/1/source').status_code == 409


def test_live_postgres_api_reads_same_stored_values():
    """Read existing data only; no approval, migration or changes to enterprise numbers."""
    settings = load_settings(Path(__file__).resolve().parents[2]/'config/pipeline.json')
    if not settings.database_env.exists():
        pytest.skip('Local database not configured')
    with Database.from_env_file(settings.database_env) as database:
        reader = ReportReader(database.sessions, settings.workspace)
        reports = reader.reports()
        if not reports:
            pytest.skip('No stored reports')
        with TestClient(create_app(settings, reader)) as client:
            assert client.get('/api/reports').json()['reports'] == reports
            for summary in reports:
                response = client.get(f'/api/reports/{summary["run_id"]}')
                assert response.status_code == 200
                data = response.json()
                assert data == reader.report(summary['run_id'])
                assert len(data['metrics']) == 6
                csv_response = client.get(f'/api/reports/{summary["run_id"]}/export.csv')
                rows = list(csv.DictReader(StringIO(csv_response.text.lstrip('\ufeff'))))
                assert [r['value'] or None for r in rows] == [
                    None if m.get('analysis_reason') else m['value'] for m in data['metrics']]
                for row, metric in zip(rows, data['metrics']):
                    if metric.get('analysis_reason'):
                        assert row['reason'] == metric['analysis_reason']
                        assert row['extracted_value'] == (metric['extracted_value'] or '')
                assert all(m['status'] in ['pending_review', 'missing_or_ambiguous'] for m in data['metrics'])
                source = client.get(f'/api/reports/{summary["run_id"]}/source')
                assert source.status_code == 200
                if summary['pipeline'].startswith(('ssc_', 'rdp_')):
                    assert source.json()['ticker'] == summary['ticker']
                    attachment = client.get(f'/api/reports/{summary["run_id"]}/source?attachment=true')
                    if data['has_attachment']:
                        assert attachment.status_code == 200 and attachment.content.startswith(b'%PDF-')
                    else:
                        assert attachment.status_code == 404
                else:
                    assert source.content.startswith(b'%PDF-')


def test_approved_csv_hides_unreviewed_values():
    data = report_fixture()
    data['metrics'][0].update(approved_value=data['metrics'][0]['value'], review_status='approved',
                             review={'reviewer': 'Synthetic reviewer', 'reason': 'Synthetic test'})
    data['metrics'][1].update(value='0', approved_value=None, review_status='pending_review')
    rows = list(csv.DictReader(StringIO(export_csv(data, approved_only=True).lstrip('\ufeff'))))
    assert rows[0]['value'] == '-123456789012345678901' and rows[0]['review_status'] == 'approved'
    assert rows[1]['value'] == '' and rows[1]['review_status'] == 'pending_review'


def test_company_search_normalizes_ticker_and_handles_source_errors(tmp_path, monkeypatch):
    from backend.collection.models import CollectionError
    from backend.collection import rdp
    registry = tmp_path / 'sources.json'
    registry.write_text('{"ssc": {}}')
    observed = []

    def search(target, config):
        observed.append((target.ticker, target.year))
        assert config == {'ssc': {}}
        if target.ticker == 'MISSING':
            raise CollectionError('report_not_found', 'Không có báo cáo phù hợp')
        if target.ticker == 'AMBIGUOUS':
            raise CollectionError('ambiguous_report_versions', 'Có nhiều phiên bản')
        return {'ticker': target.ticker, 'company_name': 'Synthetic source issuer'}

    monkeypatch.setattr(rdp, 'search_company', search)
    with TestClient(create_app(SimpleNamespace(source_registry=registry), object())) as client:
        result = client.get('/api/companies/search', params={'ticker': ' fpt ', 'year': 2024})
        assert result.status_code == 200
        assert result.json()['ticker'] == 'FPT'
        assert result.json()['company_name'] == 'Synthetic source issuer'
        assert client.get('/api/companies/search?ticker=MISSING&year=2024').status_code == 404
        assert client.get('/api/companies/search?ticker=AMBIGUOUS&year=2024').status_code == 409
        assert client.get('/api/companies/search?ticker=../FPT&year=2024').status_code == 422
        assert client.get('/api/companies/search?ticker=').status_code == 422
        for year in ['', '1899', '2101', '2024.5']:
            assert client.get('/api/companies/search', params={'ticker': 'FPT', 'year': year}).status_code == 422
    assert observed == [('FPT', 2024), ('MISSING', 2024), ('AMBIGUOUS', 2024)]



def test_report_name_comes_from_stored_source():
    from datetime import datetime, timezone
    doc = SimpleNamespace(id=1, ticker='NEW', fiscal_year=2025, scope='consolidated')
    version = SimpleNamespace(id=2, sha256='a'*64,
                              source={'context': {'legal_name': 'Stored company name'}})
    run = SimpleNamespace(id=3, pipeline='ssc_html_statements_v1', provenance={},
                          created_at=datetime.now(timezone.utc))
    assert ReportReader.summary(doc, version, run, {})['company_name'] == 'Stored company name'
    version.source = {'expected_legal_name': 'Stored PDF issuer'}
    assert ReportReader.summary(doc, version, run, {})['company_name'] == 'Stored PDF issuer'
    version.source = {}
    assert ReportReader.summary(doc, version, run, {})['company_name'] is None


def test_collect_job_accepts_new_ticker_without_registry_entry(tmp_path, monkeypatch):
    from backend.api.jobs import JobRunner
    runner = JobRunner(SimpleNamespace(workspace=tmp_path), tmp_path/'profile.json', None)
    submitted = []
    monkeypatch.setattr(runner.executor, 'submit', lambda *args: submitted.append(args))
    try:
        job = runner.start('collect', ticker=' fpt ', year=2024)
        assert job['ticker'] == 'FPT' and job['year'] == 2024 and job['status'] == 'running'
        assert len(submitted) == 1
    finally:
        runner.close()


def test_search_without_year_returns_catalog_for_selection(tmp_path, monkeypatch):
    from backend.collection import rdp
    registry = tmp_path/'sources.json'
    registry.write_text('{"ssc": {}}')
    calls = []
    def search(ticker, config):
        calls.append(ticker)
        return {'ticker': ticker, 'reports': [{'record_id': 'a'*64, 'summary': 'Synthetic source summary'}]}
    monkeypatch.setattr(rdp, 'search_reports', search)
    with TestClient(create_app(SimpleNamespace(source_registry=registry), object())) as client:
        response = client.get('/api/companies/search?ticker=pnj')
        assert response.status_code == 200
        assert response.json()['reports'][0]['record_id'] == 'a'*64
    assert calls == ['PNJ']


def test_selected_record_job_does_not_invent_year(tmp_path, monkeypatch):
    from backend.api.jobs import JobRunner
    runner = JobRunner(SimpleNamespace(workspace=tmp_path), tmp_path/'profile.json', None)
    monkeypatch.setattr(runner.executor, 'submit', lambda *a: None)
    try:
        job = runner.start('collect', ticker='pnj', record_id='a'*64)
        assert job['ticker'] == 'PNJ' and job['year'] is None
        assert job['record_id'] == 'a'*64
    finally:
        runner.close()


@pytest.mark.parametrize('error_code', [None, 'ambiguous_report_versions', 'report_not_found'])
def test_automatic_collection_job_uses_scope_and_reports_selection_failures(tmp_path, monkeypatch, error_code):
    import json
    import subprocess
    import sys
    from backend.api.jobs import JobRunner
    work = tmp_path/'processing'
    work.mkdir()
    (work/'source.json').write_text(json.dumps({'ticker': 'SYN', 'fiscal_year': 2025, 'scope': 'consolidated'}))
    registry=tmp_path/'sources.json'
    registry.write_text(json.dumps({'ssc':{'financial_input':'ssc'}}))
    settings = SimpleNamespace(workspace=tmp_path, source_registry=registry, inference_python=Path(sys.executable), processing_directory=lambda p: None)
    runner = JobRunner(settings, tmp_path/'profile.json', None)
    monkeypatch.setattr(runner.executor, 'submit', lambda *args: None)
    calls = []
    def execute(command, **kwargs):
        calls.append(command)
        if 'collect' in command:
            if error_code:
                return subprocess.CompletedProcess(command, 1, '', json.dumps({'error_code': error_code, 'message': 'Synthetic selection failure'}))
            return subprocess.CompletedProcess(command, 0, str(work)+'\n', '')
        return subprocess.CompletedProcess(command, 0, json.dumps({'database_run_id': 123}), '')
    monkeypatch.setattr(subprocess, 'run', execute)
    try:
        job = runner.start('collect', ticker='SYN', year=2025)
        runner.execute(job, None)
        stored = runner.get(job['id'])
        assert '--record-id' not in calls[0]
        assert calls[0][calls[0].index('--year')+1] == '2025'
        assert runner.active is None
        if error_code:
            assert stored['status'] == 'failed' and stored['error_code'] == error_code
            assert 'Synthetic selection failure' in stored['message']
            assert len(calls) == 1  # Không chuẩn hóa/lưu một nguồn chưa chọn được.
        else:
            assert stored['status'] == 'completed' and stored['result']['database_run_id'] == 123
            assert len(calls) == 2
    finally:
        runner.close()


@pytest.mark.parametrize('returncode', [0, 1])
def test_dividend_collection_job_reads_utf8_output_and_keeps_its_own_failure_message(tmp_path, monkeypatch, returncode):
    import json
    import subprocess
    import sys
    from backend.api.jobs import JobRunner
    settings = SimpleNamespace(workspace=tmp_path, source_registry=None, inference_python=Path(sys.executable))
    runner = JobRunner(settings, tmp_path/'profile.json', None)
    monkeypatch.setattr(runner.executor, 'submit', lambda *args: None)
    calls = []
    def execute(command, **kwargs):
        calls.append((command, kwargs))
        error = json.dumps({'error_code': 'report_not_found', 'message': 'Không áp dụng cho cổ tức'})
        return subprocess.CompletedProcess(command, returncode, json.dumps({'supplementary_status': 'complete'}), error)
    monkeypatch.setattr(subprocess, 'run', execute)
    try:
        job = runner.start('collect-dividends', ticker='SYN', year=2023, end_year=2025)
        runner.execute(job, None)
        stored = runner.get(job['id'])
        command, options = calls[0]
        assert options['encoding'] == 'utf-8' and options['timeout'] == 900
        assert command[command.index('--end-year')+1] == '2025' and '--as-of' not in command
        assert (tmp_path/'data/jobs'/job['id']/'collect-dividends.log').exists()
        if returncode:
            assert stored['status'] == 'failed' and 'error_code' not in stored
            assert stored['message'] == 'Thu cổ tức thất bại. Xem log công việc; bộ nguồn trước được giữ nguyên.'
        else:
            assert stored['status'] == 'completed' and stored['result'] == {'supplementary_status': 'complete'}
    finally:
        runner.close()


def test_csv_neutralizes_formulas_started_by_tab_or_carriage_return():
    report = report_fixture()
    report['metrics'][0]['label'] = '\t=UNTRUSTED()'
    report['metrics'][1]['label'] = '\r=UNTRUSTED()'
    rows = list(csv.DictReader(StringIO(export_csv(report).lstrip('\ufeff'))))
    assert rows[0]['label'] == "'\t=UNTRUSTED()" and rows[1]['label'] == "'\r=UNTRUSTED()"
