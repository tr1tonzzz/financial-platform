"""Lưu số liệu ứng viên trong transaction và đọc lại database để đối chiếu chính xác."""
from decimal import Decimal
import hashlib
import json
from sqlalchemy import select
from .models import Candidate, Document, DocumentVersion, ExtractionRun, FinancialStatement, StatementLine
from backend.extraction.parser import RULES

# Lưu đủ sáu ứng viên và các bảng nếu có, tránh tạo trùng run rồi mở session mới đọc lại đối chiếu.
def persist(source, rows, summary, sessions, statements=None):
    if len(rows) != len(RULES) or {row['metric_code'] for row in rows} != set(RULES):
        raise ValueError('Persistence requires exactly one candidate for each core metric')
    # Thời điểm thu thập/ID nhật ký thay đổi mỗi lần đọc lại; danh tính số liệu phụ thuộc vào Bản nguồn, báo cáo đích, quy tắc và nội dung trích, không phụ thuộc thời điểm nhập/thu lại.
    stable_fields = {'ticker', 'fiscal_year', 'sha256', 'scope', 'path', 'url', 'final_url',
                     'expected_legal_name', 'expected_scope', 'expected_period', 'expected_assurance', 'expected_language',
                     'context_status', 'acquisition_mode', 'published_at', 'catalog_url', 'catalog_anchor',
                     'catalog_candidate', 'catalog_context', 'selection_reason', 'collector_code_sha256', 'source_config_sha256',
                     'source_format', 'context', 'attachment'}
    if source.get('source_format') == 'rdp_json_tables':
        stable_fields.add('selected_record_id')
    canonical = {'source': {k:v for k,v in source.items() if k in stable_fields}, 'rows': rows,
                 'processing': {k:v for k,v in summary.items() if k not in {'checked_at', 'recognition_cache_entries', 'recognition_recomputed_entries'}}}
    if statements is not None:
        keys = [s['key'] for s in statements]
        if not keys or len(set(keys)) != len(keys) or any(
                [r['position'] for r in s['lines']] != list(range(len(s['lines']))) or not s['lines']
                for s in statements):
            raise ValueError('Statement set is incomplete or contains duplicate positions')
        canonical['statements'] = statements
    digest = hashlib.sha256(json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
    scope = source.get('scope', 'consolidated')
    if scope != 'consolidated' or any(row.get('scope', scope) != scope for row in rows):
        raise ValueError('Source/candidate report scope mismatch')
    # Tài liệu, phiên bản, lượt xử lý và cả sáu số liệu ứng viên được commit cùng nhau; nếu lỗi thì rollback toàn bộ báo cáo để không lưu thiếu bộ chỉ tiêu đích.
    with sessions.begin() as db:
        doc = db.scalar(select(Document).where(Document.ticker == source['ticker'],
                                               Document.fiscal_year == source['fiscal_year'], Document.scope == scope))
        if not doc:
            doc = Document(ticker=source['ticker'], fiscal_year=source['fiscal_year'], scope=scope)
            db.add(doc)
            db.flush()
        version = db.scalar(select(DocumentVersion).where(DocumentVersion.sha256 == source['sha256']))
        if not version:
            version = DocumentVersion(document_id=doc.id, sha256=source['sha256'], path=source['path'], source=source)
            db.add(version)
            db.flush()
        elif version.document_id != doc.id:
            raise ValueError('PDF version belongs to a different report target')
        run = db.scalar(select(ExtractionRun).where(ExtractionRun.input_sha256 == digest))
        if not run:
            run = ExtractionRun(document_version_id=version.id, input_sha256=digest,
                                pipeline=('rdp_json_statements_v1' if source.get('source_format') == 'rdp_json_tables'
                                          else 'pdf_financial_statements_v1' if statements is not None and source.get('source_format') == 'pdf'
                                          else 'ssc_html_statements_v1' if statements is not None else 'manual_pdf_paddle_detection_vietocr_v1'),
                                provenance={'source': source, 'processing': summary})
            db.add(run)
            db.flush()
            for row in rows:
                db.add(Candidate(extraction_run_id=run.id, metric_code=row['metric_code'],
                                 value=Decimal(row['value_vnd']) if row['value_vnd'] is not None else None,
                                 unit='VND', status=row['status'], evidence=row))
            for statement in statements or []:
                saved = FinancialStatement(extraction_run_id=run.id, statement_key=statement['key'],
                                           statement_type=statement['statement_type'], headers=statement['headers'],
                                           columns=statement['columns'], context=statement['metadata'])
                db.add(saved)
                db.flush()
                for line in statement['lines']:
                    db.add(StatementLine(statement_id=saved.id, position=line['position'],
                                         row_code=line['code'], label=line['label'], evidence=line))
        run_id = run.id
    # Dùng session mới để đọc giá trị đã commit trong database, tránh đọc cache ORM của session ghi.
    with sessions() as db:
        stored = db.scalars(select(Candidate).where(Candidate.extraction_run_id == run_id)).all()
        if len(stored) != len(RULES):
            raise ValueError('Readback target count mismatch')
        by_code = {c.metric_code: c for c in stored}
        output = []
        for row in rows:
            c = by_code[row['metric_code']]
            actual = None if c.value is None else format(c.value, 'f')
            if actual != row['value_vnd'] or c.evidence != row:
                raise ValueError('Database round-trip mismatch')
            evidence = c.evidence.get('evidence') or {}
            output.append({'ticker': source['ticker'], 'fiscal_year': source['fiscal_year'],
                           'metric_code': c.metric_code, 'value_vnd': actual, 'status': c.status,
                           'reason': row['reason'], 'pdf_page': None if evidence.get('pdf_page_index') is None else evidence['pdf_page_index']+1,
                           'raw_value': evidence.get('raw_value'), 'raw_unit': evidence.get('raw_unit'),
                           'extraction_run_id': run_id})
    return run_id, output


def read_statements(run_id, sessions):
    """Đọc lại các bảng theo thứ tự nguồn bằng session mới, không dùng cache ORM của lượt ghi."""
    with sessions() as db:
        tables = db.scalars(select(FinancialStatement).where(
            FinancialStatement.extraction_run_id == run_id).order_by(FinancialStatement.statement_key)).all()
        output = []
        for table in tables:
            lines = db.scalars(select(StatementLine).where(
                StatementLine.statement_id == table.id).order_by(StatementLine.position)).all()
            if [r.position for r in lines] != list(range(len(lines))) or any(
                    (r.position, r.row_code, r.label) != (r.evidence['position'], r.evidence['code'], r.evidence['label'])
                    for r in lines):
                raise ValueError('Database statement row identity mismatch')
            output.append({'key': table.statement_key, 'statement_type': table.statement_type,
                           'headers': table.headers, 'columns': table.columns, 'metadata': table.context,
                           'lines': [r.evidence for r in lines]})
        return output
