"""Generic writer persistence checks in disposable PostgreSQL schemas."""
import sys
import uuid
from pathlib import Path
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select, func, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.exc import IntegrityError

from backend.storage.database import Database
from backend.storage.models import Candidate, Document, ExtractionRun
from backend.storage import repository as storage
from backend.storage.migrate import upgrade_schema
from backend.settings import load_settings
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def isolated(monkeypatch):
    settings = load_settings(ROOT/'config/pipeline.json')
    if not settings.database_env.exists():
        pytest.skip('Local PostgreSQL profile not configured')
    database = Database.from_env_file(settings.database_env)
    engine = database.engine
    schema = 'generic_test_' + uuid.uuid4().hex
    with engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA {schema}'))
    temporary = create_engine(engine.url, connect_args={'options': f'-csearch_path={schema}'})
    upgrade_schema(temporary)
    sessions = sessionmaker(temporary, expire_on_commit=False)
    monkeypatch.setattr(storage, 'persist', lambda source, rows, summary, supplied_sessions=None, original=storage.persist, **kwargs: original(source, rows, summary, supplied_sessions or sessions, **kwargs))
    try:
        yield sessions
    finally:
        temporary.dispose()
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA {schema} CASCADE'))
        database.engine.dispose()


def fixtures(ticker, sha):
    source = {'ticker': ticker, 'fiscal_year': 2025, 'sha256': sha*64, 'path': 'synthetic-not-a-report.pdf'}
    values = ['-250', None, '0', '123456789012345678901', '2000', '3000']
    rows = [dict(metric_code=code, value_vnd=value, status='pending_review' if value is not None else 'missing_or_ambiguous',
                 reason=None if value is not None else 'synthetic missing', evidence=None, fixture=True)
            for code,value in zip(storage.RULES, values)]
    return source, rows


def test_two_reports_exact_decimal_null_and_idempotency(isolated):
    for ticker, sha in [('FIXTURE_A', 'a'), ('FIXTURE_B', 'b')]:
        source, rows = fixtures(ticker, sha)
        run_id, output = storage.persist(source, rows, {'checked_at': 'first', 'fixture': True})
        repeated_id, repeated = storage.persist(source, rows, {'checked_at': 'later', 'fixture': True})
        assert run_id == repeated_id and output == repeated
        assert [r['value_vnd'] for r in output] == [r['value_vnd'] for r in rows]
    with isolated() as db:
        assert db.scalar(select(func.count()).select_from(Document)) == 2
        assert db.scalar(select(func.count()).select_from(ExtractionRun)) == 2
        assert db.scalar(select(func.count()).select_from(Candidate)) == 12


def test_constraint_failure_rolls_back_whole_report(isolated):
    source, rows = fixtures('INVALID', 'c')
    rows[1]['status'] = 'pending_review'
    with pytest.raises(IntegrityError):
        storage.persist(source, rows, {'fixture': True})
    with isolated() as db:
        assert db.scalar(select(func.count()).select_from(Document)) == 0
        assert db.scalar(select(func.count()).select_from(Candidate)) == 0


@pytest.mark.parametrize('mutation', ['partial', 'duplicate'])
def test_invalid_target_set_never_commits_partial_report(isolated, mutation):
    source, rows = fixtures('INCOMPLETE', 'e')
    if mutation == 'partial':
        rows = rows[:-1]
    else:
        rows[-1] = rows[0].copy()
    with pytest.raises(ValueError, match='exactly one candidate'):
        storage.persist(source, rows, {'fixture': True})
    with isolated() as db:
        assert db.scalar(select(func.count()).select_from(Document)) == 0
        assert db.scalar(select(func.count()).select_from(ExtractionRun)) == 0
        assert db.scalar(select(func.count()).select_from(Candidate)) == 0


@pytest.mark.parametrize('verified', [True, False])
def test_store_service_validates_full_provenance_exports_and_cleans(isolated, tmp_path, monkeypatch, verified):
    """Synthetic OCR boundary, real PostgreSQL; not a financial accuracy test."""
    from dataclasses import replace
    import hashlib
    import json
    from backend.storage import service
    from backend.ocr import detection, recognition
    workspace = tmp_path/'workspace'
    work = workspace/'runtime/processing/synthetic'
    for directory in [work/'detection', work/'ocr', workspace/'data/raw']:
        directory.mkdir(parents=True)
    def save(path, payload):
        path.write_text(json.dumps(payload), encoding='utf-8')
    def sha(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    pdf = workspace/'data/raw/synthetic.pdf'
    pdf.write_bytes(b'synthetic boundary fixture, not a real report')
    config = tmp_path/'config.yml'
    config.write_text('synthetic configuration')
    lock = tmp_path/'model.json'
    weights = tmp_path/'weights.bin'
    weights.write_bytes(b'synthetic model hash fixture')
    save(lock, {'weights_sha256': sha(weights)})
    detector_models = tmp_path/'detector'
    detector_models.mkdir()
    detector_lock = tmp_path/'detector.json'
    save(detector_lock, {'files_sha256': {}})
    settings = replace(load_settings(ROOT/'config/pipeline.json'), workspace=workspace,
                       vietocr_config=config, vietocr_lock=lock, vietocr_weights=weights,
                       paddle_model_dir=detector_models, detector_lock=detector_lock)
    source, rows = fixtures('SERVICE', 'f')
    source.update(path=str(pdf.relative_to(workspace)), sha256=sha(pdf), pdf_pages=1,
                  acquisition_mode='manual_pdf', source_format='pdf')
    save(work/'source.json', source)
    crop = work/'detection/crop.png'
    crop.write_bytes(b'synthetic crop boundary')
    entry = {'id': '0:0', 'crop_path': str(crop.relative_to(workspace)), 'crop_sha256': sha(crop), 'preprocessing_version': 3}
    det_page = work/'detection/page-001.json'
    save(det_page, {'entries': [entry]})
    detector_run = {'finished_at': 'fixture', 'error': None, 'pdf_pages': 1, 'pdf_sha256': sha(pdf),
                    'pages': [{'pdf_page_index': 0}], 'dpi': 180, 'packages': {'fixture': 'test'},
                    'config': {'fixture': True}, 'model_files_sha256': {}, 'detector_code_sha256': sha(Path(detection.__file__))}
    recognition_run = {'finished_at': 'fixture', 'error': None, 'document_sha256': sha(pdf),
                       'config_sha256': sha(config), 'recognizer_model_sha256': sha(weights),
                       'recognizer_code_sha256': sha(Path(recognition.__file__)), 'packages': {'fixture': 'test'},
                       'pages': [{'pdf_page_index': 0, 'entries': 1}]}
    save(work/'detection/run.json', detector_run)
    save(work/'ocr/run.json', recognition_run)
    save(work/'ocr/page-001.json', {'pdf_page_index': 0, 'document_sha256': sha(pdf),
         'engine': 'PaddleDetection+VietOCR', 'config_sha256': sha(config), 'recognizer_model_sha256': sha(weights),
         'recognizer_code_sha256': recognition_run['recognizer_code_sha256'], 'runtime_packages': recognition_run['packages'],
         'detection_result': str(det_page.relative_to(workspace)), 'detection_sha256': sha(det_page), 'entries': [entry]})
    monkeypatch.setattr(service, 'runtime_packages', lambda packages: {'fixture': 'test'})
    monkeypatch.setattr(service, 'query_runtime', lambda *args: {'fixture': 'test'})
    # PDF thủ công dùng cùng bộ đọc bảng với PDF SSC; bảng giả lập lấy từ fixture SSC.
    from backend.extraction.statements import parse_statements
    from test_ssc_statements import fixture_payload
    rows, statements, _ = parse_statements(fixture_payload())
    monkeypatch.setattr(service.pdf_statements, 'parse_pdf_statements', lambda pages, source: (
        rows, statements, {'fixture': True, 'context': {'verified': verified, 'checks': {'fixture': verified}}, 'present_count': 6}))
    if not verified:
        with pytest.raises(ValueError, match='chưa khớp báo cáo'):
            service.store_report(work, settings, isolated)
        assert work.exists() and (work/'context-check.json').exists()
        with isolated() as db:
            assert db.scalar(select(func.count()).select_from(Candidate)) == 0
        return
    first, destination = service.store_report(work, settings, isolated)
    with isolated() as db:
        run = db.get(ExtractionRun, first)
        assert run.pipeline == 'pdf_financial_statements_v1'
        assert run.provenance['source']['context_status'] == 'verified_pdf_statements'
    assert {file.name for file in destination.iterdir()} == {'source.json', 'processing.json', 'candidates.json', 'statements.json', 'database-readback.csv'}
    repeated, _ = service.store_report(work, settings, isolated, cleanup=True)
    assert first == repeated and not work.exists()
    with isolated() as db:
        assert db.scalar(select(func.count()).select_from(Candidate)) == 6


def test_catalog_refresh_does_not_duplicate_facts_but_rule_version_does(isolated):
    source, rows = fixtures('REFRESH', 'd')
    source.update(acquisition_mode='automatic_ssc_catalog', collector_code_sha256={'rules': 'v1'},
                  collection_observation='first.json', discovery={'catalog_requests': [{'retrieved_at': 'first'}]})
    first, _ = storage.persist(source, rows, {'fixture': True})
    refreshed = {**source, 'collection_observation': 'later.json', 'retrieved_at': 'later',
                 'discovery': {'catalog_requests': [{'retrieved_at': 'later', 'sha256': 'different HTML nonce'}]}}
    repeated, _ = storage.persist(refreshed, rows, {'fixture': True})
    assert first == repeated
    upgraded, _ = storage.persist({**refreshed, 'collector_code_sha256': {'rules': 'v2'}}, rows, {'fixture': True})
    assert upgraded != first


def test_ssc_full_statements_roundtrip_idempotency_and_rollback(isolated):
    from backend.extraction.statements import parse_statements
    from backend.storage.models import FinancialStatement, StatementLine
    from test_ssc_statements import fixture_payload
    source, _ = fixtures('SSC_FIXTURE', '7')
    source.update(source_format='ssc_html_tables', acquisition_mode='automatic_ssc_catalog')
    rows, statements, summary = parse_statements(fixture_payload())
    run, _ = storage.persist(source, rows, summary, statements=statements)
    assert storage.read_statements(run, isolated) == sorted(statements, key=lambda s: s['key'])
    repeated, _ = storage.persist(source, rows, summary, statements=statements)
    assert repeated == run
    with isolated() as db:
        assert db.scalar(select(func.count()).select_from(FinancialStatement)) == 4
        assert db.scalar(select(func.count()).select_from(StatementLine)) == sum(len(s['lines']) for s in statements)
    invalid = [dict(s, lines=s['lines'][:-1]) for s in statements]
    with pytest.raises(ValueError):
        storage.persist(source, rows, summary, statements=invalid)
    invalid_rows = [dict(r) for r in rows]
    invalid_rows[0].update(status='missing_or_ambiguous', value_vnd='100')
    with pytest.raises(IntegrityError):
        storage.persist({**source, 'sha256': '8'*64}, invalid_rows, summary, statements=statements)
    with isolated() as db:
        assert db.scalar(select(func.count()).select_from(ExtractionRun)) == 1


@pytest.mark.parametrize('tamper', [None, 'bundle', 'artifact', 'coverage'])
def test_ssc_service_keeps_full_source_and_rejects_corruption(isolated, tmp_path, tamper):
    """Nguồn giả định do test tạo; lưu/đọc trên PostgreSQL thật, không kiểm độ đúng tài chính."""
    from dataclasses import replace
    import hashlib
    import json
    from backend.collection import ssc
    from backend.storage.service import store_report
    from backend.storage.repository import read_statements
    from test_ssc_statements import fixture_payload
    workspace = tmp_path/'workspace'
    work = workspace/'runtime/processing/ssc-fixture'
    work.mkdir(parents=True)
    raw = workspace/'data/raw/ssc'
    raw.mkdir(parents=True)
    payload = fixture_payload(unit=None)
    bundle = raw/'report.json'
    bundle.write_text(json.dumps(payload), encoding='utf-8')
    artifact = raw/'catalog.html'
    artifact.write_text('synthetic source fixture, not an SSC report', encoding='utf-8')
    sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    source = {'ticker': 'VNM', 'fiscal_year': 2025, 'scope': 'consolidated',
              'sha256': sha(bundle), 'path': str(bundle.relative_to(workspace)),
              'source_format': 'ssc_html_tables', 'acquisition_mode': 'automatic_ssc_catalog',
              'collector_code_sha256': ssc.LEGACY_COLLECTOR_SHA256,
              'discovery': {'complete': True, 'pages_visited': 1, 'expected_pages': 1,
                            'record_count': 1, 'records': [{'fixture': True}],
                            'snapshots': [{'path': artifact.name, 'sha256': sha(artifact)}]},
              'artifacts': [], 'observation_path': str(raw.relative_to(workspace))}
    (work/'source.json').write_text(json.dumps(source), encoding='utf-8')
    if tamper == 'bundle':
        bundle.write_text('{}', encoding='utf-8')
    elif tamper == 'artifact':
        artifact.write_text('changed fixture', encoding='utf-8')
    elif tamper == 'coverage':
        source['discovery']['complete'] = False
        (work/'source.json').write_text(json.dumps(source), encoding='utf-8')
    settings = replace(load_settings(ROOT/'config/pipeline.json'), workspace=workspace)
    if tamper:
        with pytest.raises(ValueError):
            store_report(work, settings, isolated)
        with isolated() as db:
            assert db.scalar(select(func.count()).select_from(ExtractionRun)) == 0
    else:
        run, destination = store_report(work, settings, isolated)
        candidates = json.loads((destination/'candidates.json').read_text())
        assert all(r['value_vnd'] is not None for r in candidates)
        assert all(r['evidence']['unit_evidence']['method'] == 'ssc_source_convention' for r in candidates)
        readback = json.loads((destination/'statements.json').read_text())
        assert readback == read_statements(run, isolated)
        assert sum(len(s['lines']) for s in readback) == sum(len(t['rows']) for t in payload['tables'].values())
        repeated, _ = store_report(work, settings, isolated, cleanup=True)
        assert repeated == run and not work.exists()


def test_storage_rejects_reports_outside_consolidated_scope(isolated):
    source, rows = fixtures('TEST_SCOPE', 'e')
    source['scope'] = 'separate'
    with pytest.raises(ValueError, match='scope mismatch'):
        storage.persist(source, rows, {'fixture': True}, isolated)
    with isolated() as db:
        assert db.scalar(select(func.count()).select_from(Document)) == 0
