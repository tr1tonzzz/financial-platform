"""Deletion isolation/rollback in disposable schemas; never delete live company runs."""
import hashlib
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.orm import sessionmaker

from backend.api.app import create_app
from backend.api.service import ReportReader
from backend.extraction.parser import RULES
from backend.settings import load_settings
from backend.storage.database import Database
from backend.storage.migrate import upgrade_schema
from backend.storage.models import (AuditEvent, Candidate, CandidateReview, Document, DocumentVersion,
                                              ExtractionRun, FinancialStatement, ReportReview, StatementLine)
from backend.storage.repository import persist
from backend.storage.reviews import approve_report, review_candidate
from backend.storage.runs import delete_run


@pytest.fixture
def deletion_db(tmp_path):
    settings = load_settings(Path(__file__).resolve().parents[2]/'config/pipeline.json')
    if not settings.database_env.exists():
        pytest.skip('Local PostgreSQL not configured')
    with Database.from_env_file(settings.database_env) as database:
        schema = 'deletion_test_' + uuid4().hex
        with database.engine.begin() as db:
            db.execute(text(f'CREATE SCHEMA {schema}'))
        engine = create_engine(database.engine.url, connect_args={'options': f'-csearch_path={schema}'})
        try:
            upgrade_schema(engine)
            sessions = sessionmaker(engine, expire_on_commit=False)
            raw = tmp_path/'data/raw/synthetic.json'
            raw.parent.mkdir(parents=True)
            raw.write_text('{"fixture": true}', encoding='utf-8')
            source = {'ticker': 'SYNTHETIC', 'fiscal_year': 2025, 'scope': 'consolidated',
                      'sha256': hashlib.sha256(raw.read_bytes()).hexdigest(), 'path': 'data/raw/synthetic.json',
                      'source_format': 'ssc_html_tables'}
            rows = [{'metric_code': code, 'value_vnd': '0', 'status': 'pending_review', 'reason': None,
                     'evidence': {'raw_value': '0', 'raw_unit': 'VND'}} for code in RULES]
            tables = [{'key': 'BCDKT', 'statement_type': 'balance_sheet', 'headers': [], 'columns': [],
                       'metadata': {'applicable': True}, 'lines': [
                           {'position': 0, 'code': '100', 'label': 'Synthetic line', 'cells': ['0']}]}]
            first, _ = persist(source, rows, {'fixture': 1}, sessions, statements=tables)
            second, _ = persist(source, rows, {'fixture': 2}, sessions, statements=tables)
            reader = ReportReader(sessions, tmp_path)
            detail = reader.report(first)
            approve_report(sessions, first, 'Synthetic reviewer', 'Synthetic evidence',
                           {str(m['id']): m['review_revision'] for m in detail['metrics']})
            yield sessions, engine, reader, first, second, raw
        finally:
            engine.dispose()
            with database.engine.begin() as db:
                db.execute(text(f'DROP SCHEMA {schema} CASCADE'))


def confirmation(reader, run_id):
    detail = reader.report(run_id)
    return {'expected_revisions': {str(m['id']): m['review_revision'] for m in detail['metrics']},
            'expected_dataset_revision': detail['dataset_review']['id'] if detail['dataset_review'] else 0}


def counts(sessions):
    with sessions() as db:
        return {model.__tablename__: db.scalar(select(func.count()).select_from(model)) for model in
                [Document, DocumentVersion, ExtractionRun, Candidate, FinancialStatement,
                 StatementLine, CandidateReview, ReportReview]}


def test_delete_one_run_and_reviews_preserves_shared_source_and_other_run(deletion_db):
    sessions, _, reader, first, second, raw = deletion_db
    second_before = reader.report(second)
    content = raw.read_bytes()
    with TestClient(create_app(SimpleNamespace(), reader)) as client:
        response = client.request('DELETE', f'/api/reports/{first}', json=confirmation(reader, first))
        assert response.status_code == 200 and response.json() == {'deleted_run_id': first}
        assert client.get(f'/api/reports/{first}').status_code == 404
        assert client.get(f'/api/reports/{first}/source').status_code == 404
        assert client.get(f'/api/reports/{first}/export.csv').status_code == 404
        assert client.get(f'/api/reports/{second}').json() == second_before
        assert [r['run_id'] for r in client.get('/api/reports').json()['reports']] == [second]
        assert client.request('DELETE', f'/api/reports/{first}', json=confirmation(reader, second)).status_code == 404
    assert counts(sessions) == {'documents': 1, 'document_versions': 1, 'extraction_runs': 1,
                                'candidates': 6, 'financial_statements': 1, 'statement_lines': 1,
                                'candidate_reviews': 0, 'report_reviews': 0}
    assert raw.read_bytes() == content
    with sessions() as db:
        audit = db.scalar(select(AuditEvent))
        assert audit.actor == 'test-operator'
        assert audit.entity_id == first
        assert len(audit.payload['candidate_reviews']) == 6
        assert len(audit.payload['report_reviews']) == 1
        assert audit.payload['source']['sha256'] == hashlib.sha256(content).hexdigest()
        assert audit.payload['statement_lines'][0]['label'] == 'Synthetic line'


def test_delete_final_run_keeps_source_document_and_empty_catalog(deletion_db):
    sessions, _, reader, first, second, raw = deletion_db
    for run_id in [first, second]:
        delete_run(sessions, run_id, **confirmation(reader, run_id))
    assert reader.reports() == [] and raw.exists()
    assert counts(sessions)['document_versions'] == 1


def test_stale_candidate_or_dataset_confirmation_does_not_delete(deletion_db):
    sessions, _, reader, first, _, _ = deletion_db
    stale = confirmation(reader, first)
    metric = reader.report(first)['metrics'][0]
    review_candidate(sessions, metric['id'], 'rejected', 'Synthetic', 'Changed review', metric['review_revision'])
    before = counts(sessions)
    with TestClient(create_app(SimpleNamespace(), reader)) as client:
        assert client.request('DELETE', f'/api/reports/{first}', json=stale).status_code == 409
        latest = confirmation(reader, first)
        latest['expected_dataset_revision'] = 0
        assert client.request('DELETE', f'/api/reports/{first}', json=latest).status_code == 409
    assert counts(sessions) == before


def test_audit_failure_prevents_deletion(deletion_db):
    sessions, engine, reader, first, _, _ = deletion_db
    before = counts(sessions)
    def fail_audit(connection, cursor, statement, parameters, context, executemany):
        if statement.startswith('INSERT INTO audit_events'):
            raise RuntimeError('Synthetic audit failure')
    event.listen(engine, 'before_cursor_execute', fail_audit)
    try:
        with pytest.raises(RuntimeError, match='audit failure'):
            delete_run(sessions, first, **confirmation(reader, first))
    finally:
        event.remove(engine, 'before_cursor_execute', fail_audit)
    assert counts(sessions) == before
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0


def test_deletion_failure_rolls_back_all_children(deletion_db):
    sessions, engine, reader, first, _, _ = deletion_db
    payload, before = confirmation(reader, first), counts(sessions)
    def fail_delete(connection, cursor, statement, parameters, context, executemany):
        if statement.startswith('DELETE FROM candidates'):
            raise RuntimeError('Synthetic transaction failure')
    event.listen(engine, 'before_cursor_execute', fail_delete)
    try:
        with pytest.raises(RuntimeError, match='Synthetic transaction failure'):
            delete_run(sessions, first, **payload)
    finally:
        event.remove(engine, 'before_cursor_execute', fail_delete)
    assert counts(sessions) == before


def test_active_job_and_unconfirmed_request_cannot_delete(deletion_db):
    sessions, _, reader, first, _, _ = deletion_db
    before = counts(sessions)
    with TestClient(create_app(SimpleNamespace(), reader)) as client:
        client.app.state.jobs = SimpleNamespace(lock=Lock(), active='synthetic-job', close=lambda: None)
        assert client.request('DELETE', f'/api/reports/{first}', json=confirmation(reader, first)).status_code == 409
        assert client.delete(f'/api/reports/{first}').status_code == 422
        assert client.request('DELETE', '/api/reports/0', json=confirmation(reader, first)).status_code == 422
    assert counts(sessions) == before
