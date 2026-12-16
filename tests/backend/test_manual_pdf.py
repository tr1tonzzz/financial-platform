"""PDF cấu trúc giả định do test tạo; không là kết quả trích tài chính của doanh nghiệp."""
import json
import subprocess
import sys

import pymupdf
import pytest

from backend.collection.pdf import ingest_pdf
from backend.collection.models import CollectionError, ReportTarget


@pytest.fixture
def document(tmp_path):
    path = tmp_path/'input.pdf'
    with pymupdf.open() as doc:
        doc.new_page().insert_text((40, 40), 'Synthetic PDF structure fixture; not a financial report')
        doc.save(path)
    return path


def test_import_is_explicit_immutable_and_deduplicates_bytes(document, tmp_path):
    registry = {'sources': {'VNM': {'legal_name': 'Tên pháp lý giả định'}}}
    work = ingest_pdf(document, ReportTarget('VNM', 2025), registry, tmp_path/'workspace')
    source = json.loads((work/'source.json').read_text())
    assert source['acquisition_mode'] == 'manual_pdf' and source['source_format'] == 'pdf'
    assert source['fiscal_year'] == 2025 and source['expected_legal_name'] == 'Tên pháp lý giả định'
    assert source['context_status'] == 'pending_content_verification' and 'discovery' not in source
    raw = tmp_path/'workspace'/source['path']
    assert raw.read_bytes() == document.read_bytes()
    original_time = raw.stat().st_mtime_ns
    assert ingest_pdf(document, ReportTarget('VNM', 2025), registry, tmp_path/'workspace') == work
    assert raw.stat().st_mtime_ns == original_time
    raw.write_bytes(b'changed synthetic fixture')
    with pytest.raises(CollectionError, match='đã lưu bị thay đổi'):
        ingest_pdf(document, ReportTarget('VNM', 2025), registry, tmp_path/'workspace')


def test_missing_name_conflicting_name_and_size_do_not_enter_ocr(document, tmp_path):
    target = ReportTarget('NEW', 2025)
    with pytest.raises(CollectionError, match='tên pháp lý'):
        ingest_pdf(document, target, {}, tmp_path/'workspace')
    with pytest.raises(CollectionError, match='khác mã'):
        ingest_pdf(document, target, {'sources': {'NEW': {'legal_name': 'Tên A'}}},
                   tmp_path/'workspace', legal_name='Tên B')
    with pytest.raises(CollectionError, match='dung lượng'):
        ingest_pdf(document, target, {}, tmp_path/'workspace', legal_name='Tên A', max_bytes=10)
    assert not (tmp_path/'workspace').exists()


@pytest.mark.parametrize('data', [b'', b'HTML pretending to be a PDF', b'%PDF-broken-synthetic'])
def test_bad_pdf_is_not_accepted(tmp_path, data):
    path = tmp_path/'bad.pdf'
    path.write_bytes(data)
    with pytest.raises(CollectionError):
        ingest_pdf(path, ReportTarget('FIX', 2025), {}, tmp_path/'workspace', legal_name='Tên A')
    assert not (tmp_path/'workspace').exists()


def test_encrypted_pdf_needs_cleartext_input(document, tmp_path):
    encrypted = tmp_path/'encrypted.pdf'
    with pymupdf.open(document) as doc:
        doc.save(encrypted, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw='owner', user_pw='user')
    with pytest.raises(CollectionError, match='mã hóa'):
        ingest_pdf(encrypted, ReportTarget('FIX', 2025), {}, tmp_path/'workspace', legal_name='Tên A')


def test_only_ssc_and_manual_pdf_inputs_remain(tmp_path):
    result = subprocess.run([sys.executable, '-m', 'backend', '--config', 'unused.json',
                             '--ticker', 'VNM', '--year', '2025', '--source', 'company'],
                            capture_output=True, text=True)
    assert result.returncode != 0 and "'company'" in result.stderr
    result = subprocess.run([sys.executable, '-m', 'backend', '--config', 'unused.json',
                             '--ticker', 'VNM', '--ticker', 'HPG', '--year', '2025', '--pdf', 'input.pdf'],
                            capture_output=True, text=True)
    assert result.returncode != 0 and 'đúng một --ticker' in result.stderr


def test_manual_pipeline_always_ocr_and_has_no_native_text_branch(document, tmp_path, monkeypatch):
    from backend import pipeline
    from backend.settings import PipelineSettings
    fields = {key: str(tmp_path/key) for key in PipelineSettings.__dataclass_fields__}
    fields['workspace'] = str(tmp_path/'workspace')
    config = tmp_path/'settings.json'
    config.write_text(json.dumps(fields))
    work = tmp_path/'workspace/runtime/processing/synthetic'
    work.mkdir(parents=True)
    (work/'source.json').write_text(json.dumps({'pdf_pages': 3}))
    commands = []
    def execute(command, **kwargs):
        commands.append(command)
        stage = command[5]
        output = str(work)+'\n' if stage == 'import-pdf' else json.dumps({'database_run_id': 1}) if stage == 'store' else ''
        return subprocess.CompletedProcess(command, 0, output, '')
    monkeypatch.setattr(pipeline.subprocess, 'run', execute)
    monkeypatch.setattr(sys, 'argv', ['pipeline', '--config', str(config), '--ticker', 'FIX', '--year', '2025',
                                    '--pdf', str(document), '--legal-name', 'Tên giả định'])
    pipeline.main()
    stages = [command[5] for command in commands]
    assert stages == ['import-pdf', 'migrate', 'detect', 'recognize', 'store']
    assert commands[2][commands[2].index('--pages')+1] == '1-3'
    assert commands[3][commands[3].index('--pages')+1] == 'all'


@pytest.mark.parametrize('failed_stage', [None, 'detect', 'recognize'])
def test_pdf_batches_preserve_input_and_never_store_after_ocr_failure(tmp_path, monkeypatch, failed_stage):
    from types import SimpleNamespace
    from backend import pipeline

    source = {'pdf_pages': 7, 'source_format': 'pdf'}
    (tmp_path/'source.json').write_text(json.dumps(source))
    settings = SimpleNamespace(processing_directory=lambda work: work, workspace=tmp_path,
                               detector_python=sys.executable, inference_python=sys.executable)
    commands = []
    def execute(command, **kwargs):
        commands.append(command)
        stage = command[5]
        code = 1 if stage == failed_stage else 0
        output = json.dumps({'database_run_id': 71}) if stage == 'store' else ''
        return subprocess.CompletedProcess(command, code, output, 'synthetic OCR failure' if code else '')
    monkeypatch.setattr(pipeline.subprocess, 'run', execute)
    # Chạy mới không phụ thuộc cache/model cũ; lỗi OCR phải dừng trước transaction lưu số.
    monkeypatch.setattr(pipeline, 'query_runtime', lambda *args: pytest.fail('A fresh run must not inspect the old cache'))
    if failed_stage:
        with pytest.raises(RuntimeError, match=f'PDF {failed_stage}'):
            pipeline.process_pdf(tmp_path, settings, 'config.json', resume=False, cleanup=True, batch_pages=3)
        assert 'store' not in [command[5] for command in commands]
        assert json.loads((tmp_path/'source.json').read_text()) == source
        assert any('synthetic OCR failure' in log.read_text() for log in tmp_path.glob('*.log'))
    else:
        result = pipeline.process_pdf(tmp_path, settings, 'config.json', resume=False, batch_pages=3)
        assert result == {'database_run_id': 71}
        assert [command[command.index('--pages')+1] for command in commands if command[5] == 'detect'] == ['1-3', '4-6', '7-7']
        assert ['--append' in command for command in commands if command[5] == 'detect'] == [False, True, True]
        assert [command[5] for command in commands][-2:] == ['recognize', 'store']


def test_operator_upload_stores_source_and_dispatches_only_pdf_ocr(document, tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from backend.api.app import create_app
    from backend.api.jobs import JobRunner
    from backend.collection import pdf

    registry = tmp_path/'registry.json'
    registry.write_text(json.dumps({'sources': {'VNM': {'legal_name': 'Tên giả định'}}}))
    settings = SimpleNamespace(workspace=tmp_path, source_registry=registry, inference_python=sys.executable)
    runner = JobRunner(settings, tmp_path/'config.json', None)
    commands = []

    def process(command, **kwargs):
        commands.append(command[5])
        work = Path(command[command.index('--work-dir') + 1])
        source = json.loads((work/'source.json').read_text())
        assert source['original_filename'] == 'BCTC năm.pdf'
        assert source['acquisition_mode'] == 'manual_pdf'
        assert (tmp_path/source['path']).read_bytes() == document.read_bytes()
        return subprocess.CompletedProcess(command, 0, '{"database_run_id": 71}', '')

    monkeypatch.setattr(subprocess, 'run', process)
    with TestClient(create_app(SimpleNamespace(), SimpleNamespace())) as client:
        client.app.state.jobs = runner
        params = {'ticker': 'vnm', 'year': 2025, 'filename': 'BCTC năm.pdf'}
        def send(content, **changes):
            return client.post('/api/jobs/pdf', params={**params, **changes}, content=content,
                               headers={'content-type': 'application/pdf'})

        assert send(b'').status_code == 422
        assert send(b'non-pdf').status_code == 422
        assert send(document.read_bytes(), filename='../source.pdf').status_code == 422
        with monkeypatch.context() as limit:
            limit.setattr(pdf, 'MAX_MANUAL_PDF_BYTES', 3)
            assert send(b'1234').status_code == 413
        response = send(document.read_bytes())
        assert response.status_code == 202, response.text
        runner.close()
        job = client.get('/api/jobs/'+response.json()['id']).json()
        assert job['status'] == 'completed' and job['result']['database_run_id'] == 71
        assert commands == ['process-pdf']
