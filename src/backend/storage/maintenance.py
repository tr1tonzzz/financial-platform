"""Dọn lượt chạy dư bằng kế hoạch có hash, giữ duyệt/nguồn và sao lưu trước.

Chạy ``python -m backend.storage.maintenance --config ...`` để xem kế hoạch.
Chỉ dùng --apply --expected-plan HASH sau khi đã dừng các tiến trình ghi.
Không chọn dữ liệu theo tên doanh nghiệp, số tiền hoặc số ID đặt trước.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import tarfile

from sqlalchemy import delete, select, text
from backend.settings import load_settings
from .database import Database
from .models import (Document, DocumentVersion, ExtractionRun, Candidate, CandidateReview,
                     FinancialStatement, StatementLine, ReportReview, DividendCollection,
                     DividendReview, DividendAnalysis, SavedAnalysis)

# Mọi bảng kế hoạch dọn đọc và khóa; thêm bảng có tham chiếu bản dữ liệu thì thêm vào đây.
TABLES = [Document, DocumentVersion, ExtractionRun, Candidate, CandidateReview, FinancialStatement, StatementLine,
          ReportReview, DividendCollection, DividendReview, DividendAnalysis, SavedAnalysis]


def references(value):
    """Snapshot dùng nhiều lớp tên trường; giữ cả run EPS, so sánh và nguồn bổ sung."""
    runs, collections = set(), set()
    def visit(item):
        if isinstance(item, dict):
            for key, entry in item.items():
                if (key == 'run_id' or key.endswith('_run_id')) and type(entry) is int:
                    runs.add(entry)
                if (key == 'run_ids' or key.endswith('_run_ids')) and isinstance(entry, list):
                    runs.update(i for i in entry if type(i) is int)
                if key in {'collection_id', 'dividend_collection_id'} and type(entry) is int:
                    collections.add(entry)
                if key == 'collection' and isinstance(entry, dict) and type(entry.get('id')) is int:
                    collections.add(entry['id'])
                visit(entry)
        elif isinstance(item, list):
            for entry in item: visit(entry)
    visit(value)
    return runs, collections


def retained_ids(runs, collections, snapshots):
    keep_runs, keep_collections = references(snapshots)
    keep_runs.update(r['id'] for r in runs if r['reviewed'])
    latest = {}
    for run in runs:
        family = 'pdf' if run['pipeline'] in {'pdf_financial_statements_v1', 'manual_pdf_paddle_detection_vietocr_v1'} else run['pipeline']
        key = (run['version_id'], family)
        rank = (run['pipeline'] == 'pdf_financial_statements_v1', run['id'])
        if key not in latest or rank > latest[key][0]: latest[key] = (rank, run['id'])
    keep_runs.update(item[1] for item in latest.values())
    keep_collections.update(c['id'] for c in collections if c['reviewed'])
    # Một lần thu mới chỉ thay bản chưa duyệt nếu bao phủ cả khoảng cũ và
    # có ngày chốt không sớm hơn. Khoảng nguồn độc lập vẫn được giữ.
    for item in collections:
        if not any(new['id'] > item['id'] and new['ticker'] == item['ticker']
                   and new['start_year'] <= item['start_year'] and new['end_year'] >= item['end_year']
                   and new['as_of'] >= item['as_of'] for new in collections):
            keep_collections.add(item['id'])
    by_id = {c['id']: c for c in collections}
    pending = list(keep_collections)
    while pending:
        item = by_id.get(pending.pop())
        parent = item.get('parent_id') if item else None
        if parent in by_id and parent not in keep_collections:
            keep_collections.add(parent)
            pending.append(parent)
    return keep_runs, keep_collections


def load_state(db):
    return {model.__tablename__: list(db.scalars(select(model))) for model in TABLES}


def make_plan(state, root):
    reviewed = {r.extraction_run_id for r in state['report_reviews']}
    candidate_run = {c.id: c.extraction_run_id for c in state['candidates']}
    reviewed.update(candidate_run[r.candidate_id] for r in state['candidate_reviews'])
    collection_reviews = {r.collection_id for r in state['dividend_reviews']}
    run_records = [dict(id=r.id, version_id=r.document_version_id, pipeline=r.pipeline, reviewed=r.id in reviewed)
                   for r in state['extraction_runs']]
    collection_records = [dict(id=c.id, ticker=c.ticker, start_year=c.payload['start_year'], end_year=c.payload['end_year'],
                              as_of=c.payload['as_of'], reviewed=c.id in collection_reviews,
                              parent_id=(c.payload.get('reprocessing') or {}).get('parent_collection_id'))
                          for c in state['dividend_collections']]
    # Phân tích cổ tức và nhận định phân tích/so sánh đã lưu giữ lại mọi bản dữ liệu chúng tham chiếu.
    snapshots = [s.payload for s in state['dividend_analyses']] + [s.payload for s in state['saved_analyses']]
    keep_runs, keep_collections = retained_ids(run_records, collection_records, snapshots)
    kept = [r for r in state['extraction_runs'] if r.id in keep_runs]
    version_ids = {r.document_version_id for r in kept}
    candidate_ids = {c.id for c in state['candidates'] if c.extraction_run_id in keep_runs}
    statement_ids = {s.id for s in state['financial_statements'] if s.extraction_run_id in keep_runs}
    blobs = [r.provenance for r in kept]
    blobs += [dict(path=v.path, source=v.source) for v in state['document_versions'] if v.id in version_ids]
    blobs += [c.evidence for c in state['candidates'] if c.id in candidate_ids]
    blobs += [s.context for s in state['financial_statements'] if s.id in statement_ids]
    blobs += [r.evidence for r in state['statement_lines'] if r.statement_id in statement_ids]
    blobs += [c.payload for c in state['dividend_collections'] if c.id in keep_collections]
    blobs += snapshots
    protected = set()
    seen_paths = set()
    def paths(item):
        if isinstance(item, dict):
            for value in item.values(): paths(value)
        elif isinstance(item, list):
            for value in item: paths(value)
        elif isinstance(item, str) and (item.startswith(('data/raw/', 'data/processed/', 'runtime/processing/')) or item.startswith(str(root)+'/')):
            if item in seen_paths: return
            seen_paths.add(item)
            path = (root/item).resolve()
            if path.is_relative_to(root) and path.exists(): protected.add(path)
    paths(blobs)
    hashes = {v.sha256 for v in state['document_versions'] if v.id in version_ids}
    # Kết quả chuẩn hóa được giữ theo nội dung nguồn, không theo hậu tố tên thư mục.
    processed = root/'data/processed'
    if processed.exists():
        for directory in processed.iterdir():
            source = directory/'source.json'
            if source.is_file() and json.loads(source.read_text()).get('sha256') in hashes:
                if (directory/'statements.json').exists() or any(r.pipeline == 'manual_pdf_paddle_detection_vietocr_v1' for r in kept):
                    protected.add(directory.resolve())
        collection_hashes = {c.input_sha256 for c in state['dividend_collections'] if c.id in keep_collections}
        for path in (processed/'dividends').glob('*/*.json'):
            try:
                payload = json.loads(path.read_text())
                digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            except (ValueError, UnicodeError):
                continue
            if digest in collection_hashes and path.stem == digest:
                protected.add(path.resolve())
    # OCR có hàng chục nghìn crop; tra tập tổ tiên thay vì so từng tệp với
    # mọi crop, tránh phép kiểm tham chiếu tăng theo tích hai tập dữ liệu.
    ancestors = set(protected)
    for path in protected:
        ancestors.update(p for p in path.parents if p.is_relative_to(root))
    def used(path):
        path = path.resolve()
        return path in ancestors or any(p in protected for p in path.parents)
    targets = []
    for relative in ['runtime/processing', 'data/raw/ssc/observations', 'data/raw/ssc/reports',
                     'data/raw/ssc/attachments', 'data/raw/ssc/disclosures', 'data/raw/vsdc', 'data/raw/manual']:
        directory = root/relative
        if not directory.exists(): continue
        for child in directory.iterdir():
            if child.name == 'observations' and relative == 'data/raw/manual':
                targets.extend(p for p in child.iterdir() if not used(p))
            elif not used(child): targets.append(child)
    if processed.exists():
        targets.extend(p for p in processed.iterdir() if p.name != 'dividends' and not used(p))
        directory = processed/'dividends'
        if directory.exists():
            # Đây là bản sao do code sinh; sau khi dọn sẽ xuất lại chính
            # payload được giữ trong PostgreSQL, không sửa nội dung nguồn.
            targets.extend(p for p in directory.glob('*/*.json') if not used(p))
    current_runs = {r.id for r in state['extraction_runs'] if r.id in keep_runs}
    jobs = root/'data/jobs'
    if jobs.exists():
        for directory in jobs.iterdir():
            status = directory/'status.json'
            if not status.is_file(): continue
            job = json.loads(status.read_text())
            if job.get('status') in {'running', 'queued'}:
                raise RuntimeError('Còn tác vụ chạy; đợi kết thúc trước khi dọn')
            run_refs, collection_refs = references(job)
            if (job.get('status') in {'failed', 'interrupted'} or run_refs-current_runs
                    or collection_refs-keep_collections):
                if not used(directory): targets.append(directory)
    files = []
    for path in sorted(set(targets)):
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError('Không dọn symlink hoặc đường dẫn ngoài workspace')
        entries = list(path.rglob('*')) if path.is_dir() else [path]
        if any(p.is_symlink() for p in entries): raise ValueError('Có symlink trong vùng dự kiến dọn')
        size = sum(p.stat().st_size for p in entries if p.is_file())
        files.append(dict(path=str(path.relative_to(root)), size=size, mtime_ns=path.stat().st_mtime_ns))
    plan = dict(remove_runs=sorted(r.id for r in state['extraction_runs'] if r.id not in keep_runs),
                keep_runs=sorted(keep_runs), remove_collections=sorted(c.id for c in state['dividend_collections'] if c.id not in keep_collections),
                keep_collections=sorted(keep_collections), files=files,
                review_ids=sorted(r.id for r in state['candidate_reviews'])+sorted(r.id for r in state['report_reviews']),
                dividend_review_ids=sorted(r.id for r in state['dividend_reviews']),
                saved_analysis_ids=sorted(r.id for r in state['dividend_analyses']),
                saved_note_ids=sorted(r.id for r in state['saved_analyses']))
    plan['sha256'] = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    return plan


def backup_database(engine, destination):
    choices = [Path(p) for p in [shutil.which('pg_dump')] if p]
    choices += list(Path('/opt/homebrew/opt').glob('postgresql*/bin/pg_dump'))
    choices += list(Path('/Library/PostgreSQL').glob('*/bin/pg_dump'))
    choices += [Path('.tools/postgresql/pgsql/bin/pg_dump').resolve()]
    # pg_dump từ chối server mới hơn chính nó; chọn bản cài đầu tiên có major >= server
    # (máy có thể có Homebrew bản cũ trong PATH cạnh server cài riêng bản mới).
    with engine.connect() as connection:
        server_major = int(connection.exec_driver_sql('show server_version_num').scalar()) // 10000

    def major(path):
        found = re.search(r'(\d+)(?:\.\d+)*', subprocess.run([str(path), '--version'], capture_output=True,
                                                         text=True).stdout)
        return int(found.group(1)) if found else 0
    binary = next((p for p in choices if p.is_file() and major(p) >= server_major), None)
    if binary is None: raise RuntimeError(f'Thiếu pg_dump bản {server_major} trở lên; chưa xóa dữ liệu')
    url = engine.url
    env = {**os.environ, 'PGPASSWORD': url.password or ''}
    subprocess.run([str(binary), '--host', url.host, '--port', str(url.port or 5432), '--username', url.username,
                    '--dbname', url.database, '--format=custom', '--file', str(destination)],
                   env=env, check=True, capture_output=True)
    destination.chmod(0o600)
    subprocess.run([str(binary.with_name('pg_restore')), '--list', str(destination)], check=True, capture_output=True)


def apply_plan(database, root, expected):
    destination = root/'backups/maintenance'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    destination.mkdir(parents=True, mode=0o700)
    backup_database(database.engine, destination/'database.dump')
    with database.sessions.begin() as db:
        # Khóa ghi trước khi tính lại kế hoạch; không xóa theo danh sách đã
        # cũ nếu người dùng vừa duyệt hoặc lưu thêm một phân tích.
        names = ', '.join(model.__tablename__ for model in TABLES)
        db.execute(text('LOCK TABLE '+names+' IN SHARE ROW EXCLUSIVE MODE'))
        state = load_state(db)
        plan = make_plan(state, root)
        if plan['sha256'] != expected: raise ValueError('Kế hoạch đã đổi; xem lại trước khi dọn')
        (destination/'plan.json').write_text(json.dumps(plan, ensure_ascii=False, indent=2))
        archive = destination/'retired-files.tar.gz'
        with tarfile.open(archive, 'w:gz') as target:
            for item in plan['files']: target.add(root/item['path'], arcname=item['path'])
        with tarfile.open(archive, 'r:gz') as source:
            for member in source:
                if member.isfile():
                    with source.extractfile(member) as stream:
                        while stream.read(1024*1024): pass
        run_ids = plan['remove_runs']
        candidate_ids = select(Candidate.id).where(Candidate.extraction_run_id.in_(run_ids))
        statement_ids = select(FinancialStatement.id).where(FinancialStatement.extraction_run_id.in_(run_ids))
        db.execute(delete(StatementLine).where(StatementLine.statement_id.in_(statement_ids)))
        db.execute(delete(FinancialStatement).where(FinancialStatement.extraction_run_id.in_(run_ids)))
        db.execute(delete(CandidateReview).where(CandidateReview.candidate_id.in_(candidate_ids)))
        db.execute(delete(ReportReview).where(ReportReview.extraction_run_id.in_(run_ids)))
        db.execute(delete(Candidate).where(Candidate.extraction_run_id.in_(run_ids)))
        db.execute(delete(ExtractionRun).where(ExtractionRun.id.in_(run_ids)))
        db.execute(delete(DividendReview).where(DividendReview.collection_id.in_(plan['remove_collections'])))
        db.execute(delete(DividendCollection).where(DividendCollection.id.in_(plan['remove_collections'])))
        db.execute(delete(DocumentVersion).where(~DocumentVersion.id.in_(select(ExtractionRun.document_version_id))))
        db.execute(delete(Document).where(~Document.id.in_(select(DocumentVersion.document_id))))
    for item in plan['files']:
        path = root/item['path']
        if path.stat().st_mtime_ns != item['mtime_ns']: raise RuntimeError('Tệp đã thay đổi; giữ lại và kiểm tra bản sao lưu')
        if path.is_dir(): shutil.rmtree(path)
        else: path.unlink()
    with database.sessions() as db:
        for row in db.scalars(select(DividendCollection)):
            directory = root/'data/processed/dividends'/row.ticker
            directory.mkdir(parents=True, exist_ok=True)
            (directory/(row.input_sha256+'.json')).write_text(json.dumps(row.payload, ensure_ascii=False, indent=2))
    # VACUUM thường cho PostgreSQL dùng lại không gian của các dòng đã xóa;
    # không dùng VACUUM FULL để tránh viết lại và khóa toàn bộ bảng.
    with database.engine.connect().execution_options(isolation_level='AUTOCOMMIT') as connection:
        connection.execute(text('VACUUM (ANALYZE)'))
    return dict(removed_runs=len(plan['remove_runs']), removed_collections=len(plan['remove_collections']),
                retired_bytes=sum(f['size'] for f in plan['files']), backup=str(destination), plan_sha256=plan['sha256'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--expected-plan')
    args = parser.parse_args()
    settings = load_settings(args.config)
    with Database.from_env_file(settings.database_env) as database:
        if args.apply:
            if not args.expected_plan: parser.error('--apply cần --expected-plan từ lượt xem trước')
            output = apply_plan(database, settings.workspace.resolve(), args.expected_plan)
        else:
            with database.sessions() as db: output = make_plan(load_state(db), settings.workspace.resolve())
        print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == '__main__': main()
