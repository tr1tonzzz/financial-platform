"""Luồng SSC không được tự xử lý hoặc tái sử dụng số OCR trong kho PDF."""
from contextlib import nullcontext
import json
from types import SimpleNamespace

import pytest

from backend import pipeline


@pytest.mark.parametrize('assurance', ['audited', 'unknown'])
@pytest.mark.parametrize('has_attachment', [True, False])
def test_ssc_storage_never_prepares_or_runs_pdf(tmp_path, monkeypatch, assurance, has_attachment):
    from backend.storage import database, service
    from backend.collection import pdf
    work = tmp_path/'processing'; work.mkdir()
    (work/'source.json').write_text(json.dumps({'source_format': 'ssc_html_tables',
        'context': {'assurance': assurance}, 'attachment': {'sha256': 'b'*64} if has_attachment else None}))
    settings = SimpleNamespace(processing_directory=lambda path: path, database_env='unused')
    calls = []
    def store(path, settings, sessions, cleanup):
        calls.append((path, cleanup))
        return 9, path
    def forbidden(*args, **kwargs):
        pytest.fail('SSC must never invoke a PDF stage')
    monkeypatch.setattr(database.Database, 'from_env_file', lambda _: nullcontext(SimpleNamespace(sessions=None)))
    monkeypatch.setattr(service, 'store_report', store)
    monkeypatch.setattr(pdf, 'prepare_ssc_pdf', forbidden)
    monkeypatch.setattr(pipeline, 'process_pdf', forbidden)
    result = pipeline.process_ssc(work, settings, cleanup=True)
    assert calls == [(work, True)]
    assert result['database_run_id'] == 9 and result['primary_source'] == 'ssc_table'
    assert result['source_policy'] == 'ssc_only' and result['supplement_run_id'] is None
    assert result['attachment_role'] == 'manual_cross_check'


def test_pdf_cannot_enter_the_ssc_pipeline(tmp_path):
    (tmp_path/'source.json').write_text(json.dumps({'source_format': 'pdf'}))
    settings = SimpleNamespace(processing_directory=lambda path: path)
    with pytest.raises(ValueError, match='chỉ nhận bảng SSC'):
        pipeline.process_ssc(tmp_path, settings)
