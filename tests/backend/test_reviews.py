"""Review lifecycle and concurrency in disposable schemas, never review live company data."""
import uuid
from pathlib import Path
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from backend.settings import load_settings
from backend.storage.database import Database
from backend.storage.migrate import upgrade_schema
from backend.storage.models import Candidate, CandidateReview
from backend.storage.repository import persist
from backend.storage.reviews import ReviewConflict, review_candidate
from backend.api.service import ReportReader
from backend.api.jobs import JobRunner


@pytest.fixture
def review_db():
    settings = load_settings(Path(__file__).resolve().parents[2]/'config/pipeline.json')
    if not settings.database_env.exists():
        pytest.skip('Local database not configured')
    with Database.from_env_file(settings.database_env) as database:
        schema = 'review_test_' + uuid.uuid4().hex
        with database.engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA {schema}'))
        engine = create_engine(database.engine.url, connect_args={'options': f'-csearch_path={schema}'})
        try:
            upgrade_schema(engine)
            sessions = sessionmaker(engine, expire_on_commit=False)
            from backend.extraction.parser import RULES
            rows = [{'metric_code': code, 'value_vnd': None if code == 'cfo' else '0',
                     'status': 'missing_or_ambiguous' if code == 'cfo' else 'pending_review',
                     'reason': 'synthetic missing' if code == 'cfo' else None,
                     'evidence': {'raw_value': '0', 'raw_unit': 'VND', 'row_code': 'test'}} for code in RULES]
            source = {'ticker': 'SYNTHETIC', 'fiscal_year': 2025, 'sha256': 'f'*64, 'path': 'synthetic.pdf'}
            run_id, _ = persist(source, rows, {'fixture': True}, sessions)
            with sessions() as db:
                candidates = {c.metric_code: c.id for c in db.scalars(select(Candidate))}
            yield sessions, run_id, candidates
        finally:
            engine.dispose()
            with database.engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA {schema} CASCADE'))


def test_review_cas_history_and_immutable_candidates(review_db, tmp_path):
    sessions, run_id, ids = review_db
    candidate_id = ids['total_assets']
    approved = review_candidate(sessions, candidate_id, 'approved', 'Synthetic reviewer', 'Synthetic evidence checked', 0)
    with pytest.raises(ReviewConflict):
        review_candidate(sessions, candidate_id, 'rejected', 'Reviewer two', 'Stale browser', 0)
    rejected = review_candidate(sessions, candidate_id, 'rejected', 'Reviewer two', 'Synthetic rejection', approved['id'])
    reader = ReportReader(sessions, tmp_path)
    data = reader.report(run_id)
    metric = next(m for m in data['metrics'] if m['id'] == candidate_id)
    assert metric['review_revision'] == rejected['id'] and metric['approved_value'] is None
    assert [r['decision'] for r in metric['reviews']] == ['approved', 'rejected']
    with sessions() as db:
        candidate = db.get(Candidate, candidate_id)
        assert candidate.status == 'pending_review' and str(candidate.value) == '0'
        assert len(db.scalars(select(CandidateReview)).all()) == 2
    assert data['counts']['rejected'] == 1


def test_cannot_approve_missing_or_blank_review(review_db):
    sessions, _, ids = review_db
    with pytest.raises(ValueError, match='thiếu'):
        review_candidate(sessions, ids['cfo'], 'approved', 'Synthetic reviewer', 'Reason', 0)
    with pytest.raises(ValueError):
        review_candidate(sessions, ids['total_assets'], 'approved', '  ', 'Reason', 0)
    with sessions() as db:
        assert not db.scalars(select(CandidateReview)).all()


def test_job_scope_and_restart_state(tmp_path, review_db):
    import json
    sessions, _, _ = review_db
    registry = tmp_path/'sources.json'
    registry.write_text(json.dumps({'sources': {'VNM': {}, 'HPG': {}}}))
    from types import SimpleNamespace
    settings = SimpleNamespace(workspace=tmp_path, source_registry=registry)
    path = tmp_path/'data/jobs'/('a'*32)
    path.mkdir(parents=True)
    (path/'status.json').write_text(json.dumps({'id': 'a'*32, 'status': 'running'}))
    runner = JobRunner(settings, tmp_path/'profile.json', sessions)
    try:
        assert runner.get('a'*32)['status'] == 'interrupted'
        with pytest.raises(ValueError): runner.start('collect', ticker='../FPT', year=2025)
        with pytest.raises(ValueError): runner.start('collect', ticker='VNM', year=None)
        with pytest.raises(LookupError): runner.get('../outside')
        runner.active = 'running'
        with pytest.raises(RuntimeError): runner.start('collect', ticker='VNM', year=2025)
    finally:
        runner.close()


def complete_dataset(sessions):
    from backend.extraction.parser import RULES
    rows = [{'metric_code': code, 'value_vnd': '0', 'status': 'pending_review', 'reason': None,
             'evidence': {'raw_value': '0', 'raw_unit': 'VND', 'row_code': 'synthetic'}} for code in RULES]
    source = {'ticker': 'TEST_FULL', 'fiscal_year': 2025, 'sha256': 'e'*64, 'path': 'synthetic-full.json'}
    statements = [{'key': 'SYNTHETIC_TABLE', 'statement_type': 'balance_sheet', 'headers': ['Synthetic'],
                   'columns': [], 'metadata': {'applicable': True},
                   'lines': [{'position': 0, 'code': 'test', 'label': 'Synthetic row', 'cells': []}]}]
    run_id, _ = persist(source, rows, {'fixture': True}, sessions, statements=statements)
    with sessions() as db:
        ids = [c.id for c in db.scalars(select(Candidate).where(Candidate.extraction_run_id == run_id).order_by(Candidate.id))]
    return run_id, ids


def test_approve_six_metrics_api_keeps_tables_unreviewed_and_corrections(review_db, tmp_path):
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from backend.api.app import create_app
    from backend.storage.models import ReportReview
    from backend.api.service import export_csv
    import csv
    from io import StringIO
    sessions, other_run, _ = review_db
    run_id, ids = complete_dataset(sessions)
    amended = review_candidate(sessions, ids[0], 'approved', 'Synthetic reviewer', 'Checked', 0,
                               correction={'value': '12345678901234567890', 'reason': 'Synthetic correction'})
    revisions = {str(i): amended['id'] if i == ids[0] else 0 for i in ids}
    reader = ReportReader(sessions, tmp_path)
    with TestClient(create_app(SimpleNamespace(), reader)) as client:
        response = client.post(f'/api/reports/{run_id}/metric-reviews', json={
            'reviewer': 'Synthetic reviewer', 'reason': 'Checked six values', 'expected_revisions': revisions})
        assert response.status_code == 201 and len(response.json()['reviews']) == 6
        assert client.post(f'/api/reports/{run_id}/metric-reviews', json={
            'reviewer': 'Synthetic reviewer', 'reason': 'Stale confirmation', 'expected_revisions': revisions}).status_code == 409
    report = reader.report(run_id)
    assert report['counts']['approved'] == 6 and not report['dataset_approved']
    assert report['dataset_review'] is None and report['dataset_reviews'] == []
    assert report['statements'][0]['review_status'] == 'source_unreviewed'
    metric = next(m for m in report['metrics'] if m['id'] == ids[0])
    assert metric['approved_value'] == '12345678901234567890' and metric['extracted_value'] == '0'
    assert metric['correction_reason'] == 'Synthetic correction'
    rows = list(csv.DictReader(StringIO(export_csv(report, approved_only=True).lstrip('\ufeff'))))
    assert all(row['value'] and row['review_status'] == 'approved' for row in rows)
    assert reader.report(other_run)['counts']['approved'] == 0
    with sessions() as db:
        assert not db.scalars(select(ReportReview)).all()
        assert all(c.value == 0 for c in db.scalars(select(Candidate).where(Candidate.extraction_run_id == run_id)))


@pytest.mark.parametrize('problem', ['missing_value', 'missing_evidence', 'missing_candidate'])
def test_approve_six_metrics_rejects_incomplete_data_atomically(review_db, problem):
    from backend.storage.reviews import approve_core_metrics
    sessions, _, _ = review_db
    run_id, ids = complete_dataset(sessions)
    with sessions.begin() as db:
        candidate = db.get(Candidate, ids[-1])
        if problem == 'missing_value':
            candidate.value, candidate.status = None, 'missing_or_ambiguous'
        elif problem == 'missing_evidence':
            candidate.evidence = {}
        else:
            db.delete(candidate)
    with pytest.raises(ValueError):
        approve_core_metrics(sessions, run_id, 'Synthetic reviewer', 'Check six values', {str(i): 0 for i in ids})
    with sessions() as db:
        assert not db.scalars(select(CandidateReview)).all()


def test_approve_six_metrics_checks_exact_ids_and_route_validation(review_db, tmp_path):
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from backend.api.app import create_app
    sessions, _, _ = review_db
    run_id, ids = complete_dataset(sessions)
    payload = {'reviewer': 'Synthetic', 'reason': 'Check six values', 'expected_revisions': {str(i): 0 for i in ids}}
    with TestClient(create_app(SimpleNamespace(), ReportReader(sessions, tmp_path))) as client:
        assert client.post(f'/api/reports/{run_id}/metric-reviews', json={**payload, 'reviewer': ' '}).status_code == 422
        assert client.post(f'/api/reports/{run_id}/metric-reviews', json={**payload, 'expected_revisions': {}}).status_code == 422
        assert client.post('/api/reports/999999/metric-reviews', json=payload).status_code == 404
        wrong = {str(i): 0 for i in ids[1:]}
        wrong['999999'] = 0
        assert client.post(f'/api/reports/{run_id}/metric-reviews', json={**payload, 'expected_revisions': wrong}).status_code == 409
    with sessions() as db:
        assert not db.scalars(select(CandidateReview)).all()


def test_approve_six_metrics_rolls_back_if_inserting_reviews_fails(review_db):
    from backend.storage.reviews import approve_core_metrics
    from sqlalchemy import event
    sessions, _, _ = review_db
    run_id, ids = complete_dataset(sessions)
    engine = sessions.kw['bind']
    def fail_insert(connection, cursor, statement, parameters, context, executemany):
        if statement.startswith('INSERT INTO candidate_reviews'):
            raise RuntimeError('Synthetic insert failure')
    event.listen(engine, 'before_cursor_execute', fail_insert)
    try:
        with pytest.raises(RuntimeError, match='Synthetic insert failure'):
            approve_core_metrics(sessions, run_id, 'Synthetic', 'Check six values', {str(i): 0 for i in ids})
    finally:
        event.remove(engine, 'before_cursor_execute', fail_insert)
    with sessions() as db:
        assert not db.scalars(select(CandidateReview)).all()


def test_bulk_approval_whole_snapshot_and_later_individual_decision(review_db, tmp_path):
    from backend.storage.reviews import approve_report
    from backend.storage.models import ReportReview
    from backend.api.service import export_csv
    import csv
    from io import StringIO
    sessions, _, _ = review_db
    run_id, ids = complete_dataset(sessions)
    approved = approve_report(sessions, run_id, 'Synthetic reviewer', 'All synthetic data checked', {str(i): 0 for i in ids})
    reader = ReportReader(sessions, tmp_path)
    report = reader.report(run_id)
    assert report['dataset_approved'] and report['counts']['approved'] == 6
    assert report['statements'][0]['review_status'] == 'approved'
    assert report['dataset_review']['id'] == approved['id']
    rows = list(csv.DictReader(StringIO(export_csv(report, approved_only=True).lstrip('\ufeff'))))
    assert all(row['value'] == '0' and row['review_status'] == 'approved' for row in rows)
    with sessions() as db:
        assert len(db.scalars(select(CandidateReview)).all()) == 6
        assert len(db.scalars(select(ReportReview)).all()) == 1
        assert all(c.status == 'pending_review' for c in db.scalars(select(Candidate).where(Candidate.extraction_run_id == run_id)))
    with pytest.raises(ReviewConflict):
        approve_report(sessions, run_id, 'Synthetic reviewer', 'Stale request', {str(i): 0 for i in ids})
    review_candidate(sessions, ids[0], 'rejected', 'Synthetic reviewer', 'Later individual check', approved['candidate_revisions'][str(ids[0])])
    changed = reader.report(run_id)
    assert not changed['dataset_approved'] and changed['counts']['approved'] == 5
    assert changed['statements'][0]['review_status'] == 'source_unreviewed'
    assert changed['dataset_review']['id'] == approved['id']
    assert next(r for r in reader.reports() if r['run_id'] == run_id)['dataset_approved'] is False


def test_bulk_missing_and_foreign_candidates_never_partially_commit(review_db):
    from backend.storage.reviews import approve_report
    from backend.storage.models import ReportReview
    sessions, run_id, ids = review_db
    expected = {str(i): 0 for i in ids.values()}
    with pytest.raises(ValueError, match='thiếu'):
        approve_report(sessions, run_id, 'Synthetic reviewer', 'Incomplete dataset', expected)
    wrong = dict(expected)
    wrong[str(999999)] = wrong.pop(str(next(iter(ids.values()))))
    with pytest.raises(ReviewConflict):
        approve_report(sessions, run_id, 'Synthetic reviewer', 'Wrong dataset', wrong)
    with sessions() as db:
        assert not db.scalars(select(CandidateReview)).all()
        assert not db.scalars(select(ReportReview)).all()


def test_bulk_api_and_stale_review_rollback(review_db, tmp_path):
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from backend.api.app import create_app
    from backend.storage.models import ReportReview
    sessions, _, _ = review_db
    run_id, ids = complete_dataset(sessions)
    previous = review_candidate(sessions, ids[-1], 'approved', 'Synthetic reviewer', 'Individual approval', 0)
    payload = {'reviewer': 'Synthetic reviewer', 'reason': 'Dataset review', 'expected_revisions': {str(i): 0 for i in ids}}
    with TestClient(create_app(SimpleNamespace(), ReportReader(sessions, tmp_path))) as client:
        assert client.post(f'/api/reports/{run_id}/reviews', json=payload).status_code == 409
        with sessions() as db:
            assert len(db.scalars(select(CandidateReview)).all()) == 1
            assert not db.scalars(select(ReportReview)).all()
        payload['expected_revisions'][str(ids[-1])] = previous['id']
        assert client.post(f'/api/reports/{run_id}/reviews', json={**payload, 'reviewer': ' '}).status_code == 422
        assert client.post(f'/api/reports/{run_id}/reviews', json=payload).status_code == 201
        data = client.get(f'/api/reports/{run_id}').json()
        assert data['dataset_approved'] and len(data['dataset_reviews']) == 1


def test_bulk_blocks_known_statement_discrepancy(review_db):
    from backend.storage.reviews import approve_report
    from backend.storage.models import ExtractionRun, ReportReview
    sessions, _, _ = review_db
    run_id, ids = complete_dataset(sessions)
    with sessions.begin() as db:
        run = db.get(ExtractionRun, run_id)
        run.provenance = {**run.provenance, 'processing': {'balance_checks': [{'status': 'fail'}]}}
    with pytest.raises(ValueError, match='chênh lệch'):
        approve_report(sessions, run_id, 'Synthetic reviewer', 'Dataset with discrepancy', {str(i): 0 for i in ids})
    with sessions() as db:
        assert not db.scalars(select(CandidateReview)).all()
        assert not db.scalars(select(ReportReview)).all()


def test_individual_correction_preserves_machine_value_and_exact_audit(review_db, tmp_path):
    sessions, run_id, ids = review_db
    new_value = '-123456789012345678901234567890'
    result = review_candidate(sessions, ids['total_assets'], 'approved', 'Synthetic reviewer', 'Check synthetic source', 0,
                              correction={'value': new_value, 'reason': 'Synthetic OCR digit error'})
    metric = next(m for m in ReportReader(sessions, tmp_path).report(run_id)['metrics'] if m['id'] == ids['total_assets'])
    assert metric['extracted_value'] == '0' and metric['value'] == new_value and metric['approved_value'] == new_value
    assert result['change']['before'] == '0' and result['change']['after'] == new_value
    with sessions() as db:
        assert str(db.get(Candidate, ids['total_assets']).value) == '0'
    again = review_candidate(sessions, ids['total_assets'], 'approved', 'Synthetic reviewer', 'Repeat synthetic check', result['id'])
    assert again['corrected_value'] == new_value
    with pytest.raises(ValueError):
        review_candidate(sessions, ids['total_assets'], 'approved', 'Synthetic reviewer', 'Invalid correction', again['id'], correction={'value': '1.5', 'reason': 'No rounding'})
    with pytest.raises(ReviewConflict):
        review_candidate(sessions, ids['total_assets'], 'approved', 'Synthetic reviewer', 'Stale correction', 0, correction={'value': '10', 'reason': 'Stale'})


def corrected_table_dataset(sessions):
    from backend.storage.models import FinancialStatement, StatementLine
    run_id, ids = complete_dataset(sessions)
    with sessions.begin() as db:
        table = db.scalar(select(FinancialStatement).where(FinancialStatement.extraction_run_id == run_id))
        table.statement_key = 'KQKD'
        table.columns = [{'position': 0, 'label': 'Năm nay', 'column_role': 'current'}]
        table.context = {'applicable': True, 'unit_evidence': {'unit': 'VND'}}
        line = db.scalar(select(StatementLine).where(StatementLine.statement_id == table.id))
        line.row_code = '60'
        line.evidence = {**line.evidence, 'code': '60', 'cells': ['0']}
        candidate = db.scalar(select(Candidate).where(Candidate.extraction_run_id == run_id, Candidate.metric_code == 'net_income_total'))
        candidate.evidence = {**candidate.evidence, 'evidence': {'statement_key': 'KQKD', 'row_position': 0, 'raw_value': '0',
                                 'raw_unit': 'VND', 'row_code': '60', 'columns': [{'position': 0, 'label': 'Năm nay'}]}}
    return run_id, ids


def test_table_correction_flows_into_core_and_approved_view(review_db, tmp_path):
    from backend.storage.reviews import approve_report
    from backend.storage.repository import read_statements
    sessions, _, _ = review_db
    run_id, ids = corrected_table_dataset(sessions)
    cell = {'statement_key': 'KQKD', 'row_position': 0, 'column_position': 0, 'value': '(1,234)', 'reason': 'Synthetic OCR sign error'}
    approve_report(sessions, run_id, 'Synthetic reviewer', 'Synthetic source checked', {str(i): 0 for i in ids}, cell_corrections=[cell])
    data = ReportReader(sessions, tmp_path).report(run_id)
    net = next(m for m in data['metrics'] if m['metric_code'] == 'net_income_total')
    assert net['value'] == '-1234' and net['extracted_value'] == '0'
    assert data['statements'][0]['lines'][0]['cells'] == ['0']
    assert data['statements'][0]['lines'][0]['reviewed_cells'] == ['-1234']
    assert read_statements(run_id, sessions)[0]['lines'][0]['cells'] == ['0']
    with sessions() as db:
        assert db.get(Candidate, net['id']).value == 0


def test_conflicting_or_invalid_table_corrections_rollback_all(review_db):
    from backend.storage.reviews import approve_report
    from backend.storage.models import ReportReview
    sessions, _, _ = review_db
    run_id, ids = corrected_table_dataset(sessions)
    with sessions() as db:
        net_id = db.scalar(select(Candidate.id).where(Candidate.extraction_run_id == run_id, Candidate.metric_code == 'net_income_total'))
    expected = {str(i): 0 for i in ids}
    cell = {'statement_key': 'KQKD', 'row_position': 0, 'column_position': 0, 'value': '100', 'reason': 'Synthetic edit'}
    for cells in [[{**cell, 'column_position': 9}], [{**cell, 'value': 'not a number'}], [cell, cell]]:
        with pytest.raises(ValueError):
            approve_report(sessions, run_id, 'Synthetic reviewer', 'Synthetic check', expected, cell_corrections=cells)
    with pytest.raises(ValueError, match='khớp'):
        approve_report(sessions, run_id, 'Synthetic reviewer', 'Synthetic check', expected,
                       corrections={str(net_id): {'value': '200', 'reason': 'Conflicting core'}}, cell_corrections=[cell])
    with sessions() as db:
        assert not db.scalars(select(CandidateReview)).all()
        assert not db.scalars(select(ReportReview)).all()


def test_bulk_core_correction_does_not_revert_later_individual_fix(review_db, tmp_path):
    from backend.storage.reviews import approve_report
    sessions, _, _ = review_db
    run_id, ids = corrected_table_dataset(sessions)
    reader = ReportReader(sessions, tmp_path)
    net_id = next(m['id'] for m in reader.report(run_id)['metrics'] if m['metric_code'] == 'net_income_total')
    first = approve_report(sessions, run_id, 'Synthetic reviewer', 'Synthetic check', {str(i): 0 for i in ids},
                           corrections={str(net_id): {'value': '100', 'reason': 'Synthetic first fix'}})
    changed = review_candidate(sessions, net_id, 'approved', 'Synthetic reviewer', 'Later source check', first['candidate_revisions'][str(net_id)],
                               correction={'value': '200', 'reason': 'Synthetic second fix'})
    assert changed['change']['before'] == '100'
    data = reader.report(run_id)
    approve_report(sessions, run_id, 'Synthetic reviewer', 'Reapprove current values', {str(m['id']): m['review_revision'] for m in data['metrics']})
    reviewed = reader.report(run_id)
    assert next(m for m in reviewed['metrics'] if m['id'] == net_id)['approved_value'] == '200'
    assert reviewed['statements'][0]['lines'][0]['reviewed_cells'] == ['200']


def test_correcting_source_subtotal_allows_atomic_dataset_approval(review_db, tmp_path):
    from backend.storage.models import FinancialStatement, StatementLine, ExtractionRun
    from backend.storage.reviews import approve_report
    sessions, _, _ = review_db
    run_id, ids = complete_dataset(sessions)
    with sessions.begin() as db:
        table = db.scalar(select(FinancialStatement).where(FinancialStatement.extraction_run_id == run_id))
        db.query(StatementLine).filter(StatementLine.statement_id == table.id).delete()
        table.statement_key = 'BCDKT'
        table.columns = [{'position': 0, 'label': 'Số cuối kỳ'}]
        for position, (code, value) in enumerate([('270', '100'), ('300', '40'), ('400', '60'), ('410', '70'), ('430', '0')]):
            evidence = {'position': position, 'code': code, 'label': 'Synthetic balance row', 'cells': [value]}
            db.add(StatementLine(statement_id=table.id, position=position, row_code=code, label=evidence['label'], evidence=evidence))
        run = db.get(ExtractionRun, run_id)
        run.provenance = {**run.provenance, 'processing': {'fixture': True, 'balance_checks': [{'status': 'fail'}]}}
    expected = {str(i): 0 for i in ids}
    with pytest.raises(ValueError, match='chênh lệch'):
        approve_report(sessions, run_id, 'Synthetic reviewer', 'Synthetic check', expected)
    approve_report(sessions, run_id, 'Synthetic reviewer', 'Source subtotal checked', expected,
                   cell_corrections=[{'statement_key': 'BCDKT', 'row_position': 3, 'column_position': 0, 'value': '60', 'reason': 'Synthetic OCR subtotal error'}])
    data = ReportReader(sessions, tmp_path).report(run_id)
    assert data['dataset_approved']
    assert data['statements'][0]['lines'][3]['cells'] == ['70']
    assert data['statements'][0]['lines'][3]['reviewed_cells'] == ['60']
    assert data['dataset_review']['cell_corrections']['BCDKT:3:0']['before'] == '70'


def test_correction_requests_reach_api_and_export_exact_values(review_db, tmp_path):
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from backend.api.app import create_app
    import csv
    from io import StringIO
    sessions, _, _ = review_db
    run_id, ids = corrected_table_dataset(sessions)
    reader = ReportReader(sessions, tmp_path)
    net_id = next(m['id'] for m in reader.report(run_id)['metrics'] if m['metric_code'] == 'net_income_total')
    with TestClient(create_app(SimpleNamespace(), reader)) as client:
        response = client.post(f'/api/candidates/{net_id}/reviews', json={'decision': 'approved', 'reviewer': 'Synthetic reviewer',
            'reason': 'Synthetic source checked', 'expected_revision': 0, 'correction': {'value': '-123456789012345678901234567890', 'reason': 'Synthetic sign and digit correction'}})
        assert response.status_code == 201
        data = client.get(f'/api/reports/{run_id}').json()
        values = list(csv.DictReader(StringIO(client.get(f'/api/reports/{run_id}/export.csv?approved_only=true').text.lstrip('\ufeff'))))
        assert values[0]['value'] == '-123456789012345678901234567890'
        assert values[0]['extracted_value'] == '0'
        assert values[0]['value_origin'] == 'human_review_correction'
        assert values[1]['value'] == '' and values[1]['extracted_value'] == ''
        revisions = {str(m['id']): m['review_revision'] for m in data['metrics']}
        response = client.post(f'/api/reports/{run_id}/reviews', json={'reviewer': 'Synthetic reviewer', 'reason': 'Rechecked source',
            'expected_revisions': revisions, 'corrections': {str(net_id): {'value': '12', 'reason': 'Final synthetic correction'}}})
        assert response.status_code == 201
        assert reader.report(run_id)['dataset_approved']


def test_core_can_correct_approved_data_and_invalidates_dataset_review(review_db, tmp_path):
    from backend.storage.reviews import approve_report, approve_core_metrics
    from backend.storage.models import CandidateReview, StatementLine
    from sqlalchemy import func
    sessions, _, _ = review_db
    run_id, ids = complete_dataset(sessions)
    reader = ReportReader(sessions, tmp_path)
    approve_report(sessions, run_id, 'Synthetic reviewer', 'Synthetic initial review', {str(i): 0 for i in ids})
    before = reader.report(run_id)
    assert before['dataset_approved']
    revisions = {str(m['id']): m['review_revision'] for m in before['metrics']}
    target = before['metrics'][0]
    with sessions() as db:
        raw_before = [(line.id, line.evidence) for line in db.scalars(select(StatementLine))]
    approve_core_metrics(sessions, run_id, 'Synthetic reviewer', 'Synthetic recheck', revisions,
                         corrections={str(target['id']): {'value': '-123456789012345678901234567890', 'reason': 'Synthetic correction after approval'}})
    after = reader.report(run_id)
    changed = next(m for m in after['metrics'] if m['id'] == target['id'])
    assert changed['approved_value'] == '-123456789012345678901234567890'
    assert changed['extracted_value'] == target['extracted_value'] == '0'
    assert changed['review_revision'] != target['review_revision']
    assert changed['reviews'][-1]['change']['before'] == '0'
    assert changed['reviews'][-1]['change']['after'] == changed['approved_value']
    assert len(changed['reviews']) == 2
    assert not after['dataset_approved']
    with sessions() as db:
        assert [(line.id, line.evidence) for line in db.scalars(select(StatementLine))] == raw_before
        count = db.scalar(select(func.count()).select_from(CandidateReview))
    with pytest.raises(ReviewConflict):
        approve_core_metrics(sessions, run_id, 'Synthetic reviewer', 'Stale client', revisions,
                             corrections={str(target['id']): {'value': '1', 'reason': 'Stale'}})
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(CandidateReview)) == count


def test_core_correction_api_is_atomic_and_preserves_latest_value(review_db, tmp_path):
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from backend.api.app import create_app
    sessions, _, _ = review_db
    run_id, ids = complete_dataset(sessions)
    reader = ReportReader(sessions, tmp_path)
    with TestClient(create_app(SimpleNamespace(), reader)) as client:
        payload = {'reviewer': 'Synthetic reviewer', 'reason': 'Synthetic source recheck',
                   'expected_revisions': {str(i): 0 for i in ids},
                   'corrections': {str(ids[0]): {'value': '123', 'reason': 'Synthetic correction'}}}
        assert client.post(f'/api/reports/{run_id}/metric-reviews', json=payload).status_code == 201
        current = reader.report(run_id)
        payload['expected_revisions'] = {str(m['id']): m['review_revision'] for m in current['metrics']}
        payload['corrections'] = {str(ids[1]): {'value': '1.5', 'reason': 'Invalid integer'}}
        assert client.post(f'/api/reports/{run_id}/metric-reviews', json=payload).status_code == 422
        assert reader.report(run_id) == current
        payload['corrections'] = {}
        assert client.post(f'/api/reports/{run_id}/metric-reviews', json=payload).status_code == 201
        assert next(m for m in reader.report(run_id)['metrics'] if m['id'] == ids[0])['value'] == '123'
