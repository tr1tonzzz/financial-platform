"""Lớp đọc dùng chung cho API và xuất CSV; không tự coi số ứng viên là số đã xác nhận."""
import csv
import hashlib
from io import StringIO
from contextlib import contextmanager
from pathlib import Path
from sqlalchemy import func, select
from backend.storage.models import AuditEvent, Candidate, Document, DocumentVersion, ExtractionRun, CandidateReview, ReportReview
from backend.storage.repository import read_statements
from backend.storage.reviews import serialize, effective_report_review
from backend.extraction.parser import RULES

from backend.metrics import DEFINITIONS


# Ghép dữ liệu máy trích, lịch sử duyệt và nguồn để frontend đọc qua một hợp đồng thống nhất.
class ReportReader:
    def __init__(self, sessions, workspace, comparison_groups=None):
        self.sessions = sessions
        self.workspace = Path(workspace)
        self.comparison_groups = comparison_groups or []

    @contextmanager
    def snapshot(self):
        """Mở một phiên REPEATABLE READ dùng chung cho mọi lần đọc bên trong.

        Các bản BCTC và quyết định duyệt được đọc trên cùng một snapshot PostgreSQL,
        nên một lần phân tích không trộn revision trước và sau một thao tác duyệt đồng thời.
        """
        with self.sessions() as session:
            session.connection(execution_options={'isolation_level': 'REPEATABLE READ'})

            @contextmanager
            def shared_session():
                yield session
            yield ReportReader(shared_session, self.workspace, self.comparison_groups), session

    def industry_catalog(self):
        from backend.storage.industry_catalog import read_catalog
        with self.sessions() as session:
            return read_catalog(session, self.comparison_groups)

    def analyze(self, run_ids, mode, kind, baseline=None, start_year=None, end_year=None, dividend_collection_id=None, reference_date=None, source_policy='selected', comparison_group=None,
                reference_price_vnd=None):
        """Đọc mọi bản/decision trong cùng snapshot PostgreSQL để không trộn revision giữa các kỳ."""
        from backend.analytics import analyze_reports
        from backend.company_catalog import selected_group
        if comparison_group is not None and kind != 'comparison':
            raise ValueError('Nhóm ngành chỉ dùng cho so sánh doanh nghiệp')
        if source_policy not in {'selected', 'ssc_first', 'ssc_only'} or (source_policy != 'selected' and kind != 'dividend'):
            raise ValueError('Chính sách nguồn chỉ áp dụng cho phân tích cổ tức')
        if kind != 'dividend' and dividend_collection_id is not None:
            raise ValueError('Bộ nguồn cổ tức chỉ dùng cho phân tích cổ tức')
        if kind != 'dividend' and reference_date is not None:
            raise ValueError('Ngày cơ sở cổ phiếu chỉ dùng cho phân tích cổ tức')
        with self.snapshot() as (reader, session):
            group = (selected_group(reader.industry_catalog()['groups'], comparison_group)
                     if comparison_group is not None else None)
            reports = [reader.report(run_id) for run_id in run_ids]
            if (start_year is None) != (end_year is None):
                raise ValueError('Chọn đủ năm bắt đầu và kết thúc')
            if start_year is not None and (end_year < start_year or end_year - start_year >= 20):
                raise ValueError('Giai đoạn phải theo thứ tự và tối đa 20 năm')
            if start_year is not None and any(not start_year <= r['fiscal_year'] <= end_year for r in reports):
                raise ValueError('Bản dữ liệu không thuộc giai đoạn đã chọn')
            years = list(range(start_year, end_year+1)) if start_year is not None else None
            if kind == 'dividend':
                if baseline is not None:
                    raise ValueError('Phân tích cổ tức không nhận doanh nghiệp làm mốc')
                from backend.dividends import analyze_dividends
                from backend.storage.dividends import read_collection
                if reports:
                    ledger = read_collection(session, reports[0]['ticker'], dividend_collection_id,
                                             years=years, prefer_approved=mode == 'approved')
                elif dividend_collection_id is not None:
                    from backend.storage.models import DividendCollection
                    collection = session.get(DividendCollection, dividend_collection_id)
                    ledger = read_collection(session, collection.ticker, collection.id) if collection else None
                else:
                    ledger = None
                if dividend_collection_id is not None and ledger is None:
                    raise LookupError('Bộ nguồn cổ tức không thuộc doanh nghiệp đã chọn')
                plan = None
                if source_policy in {'ssc_first', 'ssc_only'}:
                    # Tên ssc_first cũ còn nhận để client cũ không tự quay lại
                    # ghép số PDF. Các snapshot đã lưu vẫn được đọc nguyên vẹn.
                    from backend.dividends.sources import ssc_source_plan
                    plan = ssc_source_plan(reports, mode, ledger=ledger, requested_years=years)
                return analyze_dividends(reports, mode, requested_years=years, ledger=ledger, reference_date=reference_date,
                                         source_plan=plan, reference_price_vnd=reference_price_vnd)
            # PDF còn đọc được trong kho để đối chiếu, nhưng không được đi qua
            # một run_id ghi đè để thay nguồn SSC của luồng phân tích chính.
            from backend.financial_derivations import statement_source_kind
            if any(statement_source_kind(r) != 'ssc_table' for r in reports):
                raise ValueError('Phân tích và so sánh tài chính dùng bộ bảng SSC đã xác minh; PDF dùng để đối chiếu nguồn.')
            return analyze_reports(reports, mode, kind, baseline, requested_years=years, comparison_group=group)

    def compare_versions(self, before_id, after_id, mode='approved'):
        from backend.watchlist import compare_versions
        with self.snapshot() as (reader, _):
            return compare_versions(reader.report(before_id), reader.report(after_id), mode)

    def data_issues(self, jobs=(), *, include_history=False, include_resolved=False):
        """Danh sách đối chiếu đọc trên cùng snapshot, không ghi trạng thái «đã xử lý» bằng tay."""
        from backend.data_issues import report_issues, job_issues, selected_runs, cross_source_issues
        with self.snapshot() as (reader, _):
            summaries = reader.reports()
            reports = selected_runs(summaries, include_history)
            details = {s['run_id']: reader.report(s['run_id']) for s in reports}
            items = [item for report in details.values() for item in report_issues(report)]
            # So bản mới nhất của mỗi nguồn và các bản đã duyệt (bản phân tích ưu tiên dùng);
            # bản cũ chưa duyệt chỉ là lịch sử phiên bản, không đem so giữa nguồn.
            compared = {s['run_id'] for s in selected_runs(summaries, False)} | {
                s['run_id'] for s in summaries if s['dataset_approved'] or s['review_status'] == 'approved'}
            items.extend(cross_source_issues([details.get(i) or reader.report(i) for i in sorted(compared)]))
        items.extend(job_issues(jobs))
        counts = {'open': sum(item['status'] == 'open' for item in items),
                  'resolved': sum(item['status'] == 'resolved' for item in items)}
        return {'items': [item for item in items if include_resolved or item['status'] == 'open'],
                'counts': counts, 'reports_checked': len(reports),
                'categories': {'collection': 'Thu thập', 'processing': 'Chạy chuẩn hóa',
                               'normalization': 'Trích và chuẩn hóa chỉ tiêu', 'period': 'Kỳ báo cáo',
                               'calculation': 'Đối chiếu phép tính', 'cross_source': 'Đối chiếu giữa nguồn'}}

    # Tổng hợp danh mục theo lượt xử lý và quyết định mới nhất, không gộp mất các phiên bản cùng doanh nghiệp/năm.
    def reports(self):
        with self.sessions() as db:
            joined = db.execute(select(Document, DocumentVersion, ExtractionRun)
                .join(DocumentVersion, DocumentVersion.document_id == Document.id)
                .join(ExtractionRun, ExtractionRun.document_version_id == DocumentVersion.id)
                .order_by(Document.ticker, Document.fiscal_year.desc(), ExtractionRun.created_at.desc(), ExtractionRun.id.desc())).all()
            # Chỉ lấy cột cần đếm; evidence JSONB của từng chỉ tiêu không cần cho danh mục.
            candidates = db.execute(select(Candidate.id, Candidate.extraction_run_id,
                                           Candidate.value, Candidate.status)).all()
            # Quyết định có hiệu lực là bản ghi id lớn nhất; không nạp toàn bộ lịch sử duyệt.
            latest_reviews = {review.candidate_id: review for review in db.scalars(
                select(CandidateReview).where(CandidateReview.id.in_(
                    select(func.max(CandidateReview.id)).group_by(CandidateReview.candidate_id))))}
            latest_datasets = {review.extraction_run_id: review for review in db.scalars(
                select(ReportReview).where(ReportReview.id.in_(
                    select(func.max(ReportReview.id)).group_by(ReportReview.extraction_run_id))))}
            revisions = {}
            counts = {}
            for candidate in candidates:
                item = counts.setdefault(candidate.extraction_run_id, {'present': 0, 'missing': 0, 'pending': 0, 'approved': 0, 'rejected': 0})
                review = latest_reviews.get(candidate.id)
                value = review.corrected_value if review and review.corrected_value is not None else candidate.value
                item['present'] += value is not None
                item['missing'] += value is None
                revisions.setdefault(candidate.extraction_run_id, {})[str(candidate.id)] = review.id if review else 0
                item['pending'] += candidate.status == 'pending_review' and review is None
                item['approved'] += review is not None and review.decision == 'approved'
                item['rejected'] += review is not None and review.decision == 'rejected'
            return [{**self.summary(doc, version, run, counts.get(run.id, {})),
                     'dataset_approved': effective_report_review(latest_datasets.get(run.id), revisions.get(run.id, {}))}
                    for doc, version, run in joined]

    # Tạo thông tin nhận diện và số đếm của run, phân biệt trạng thái sáu chỉ tiêu với duyệt toàn bộ bảng.
    @staticmethod
    def summary(doc, version, run, counts):
        source = run.provenance.get('source', version.source)
        # Đọc tên đã lưu với nguồn; báo cáo cũ thiếu tên vẫn có thể hiển thị bằng mã.
        company_name = ((source.get('context') or {}).get('legal_name')
                        or source.get('expected_legal_name')
                        or (version.source.get('context') or {}).get('legal_name')
                        or version.source.get('expected_legal_name'))
        return {'run_id': run.id, 'document_id': doc.id, 'version_id': version.id,
                'ticker': doc.ticker, 'company_name': company_name,
                'fiscal_year': doc.fiscal_year, 'scope': doc.scope,
                'pipeline': run.pipeline, 'created_at': run.created_at.isoformat(),
                'source_format': source.get('source_format', 'pdf'), 'sha256': version.sha256,
                'published_at': source.get('published_at'), 'retrieved_at': source.get('retrieved_at'),
                'attachment_sha256': (version.sha256 if source.get('source_format') == 'pdf'
                                      else (source.get('attachment') or {}).get('sha256')),
                'context_status': source.get('context_status'), 'selected_record_id': source.get('selected_record_id'),
                'counts': {**counts, 'total': len(RULES)},
                'review_status': 'approved' if counts.get('approved') == len(RULES) else 'partially_reviewed' if counts.get('approved', 0) or counts.get('rejected', 0) else 'unreviewed'}

    # Trả số máy trích, số đang dùng, số được duyệt và các ô bảng theo snapshot còn hiệu lực.
    def report(self, run_id):
        with self.sessions() as db:
            joined = db.execute(select(Document, DocumentVersion, ExtractionRun)
                .join(DocumentVersion, DocumentVersion.document_id == Document.id)
                .join(ExtractionRun, ExtractionRun.document_version_id == DocumentVersion.id)
                .where(ExtractionRun.id == run_id)).one_or_none()
            if joined is None:
                raise LookupError('Không tìm thấy lượt xử lý.')
            doc, version, run = joined
            stored = {c.metric_code: c for c in db.scalars(select(Candidate).where(Candidate.extraction_run_id == run_id))}
            metrics = []
            for code in RULES:
                candidate = stored.get(code)
                raw = candidate.evidence if candidate else {}
                metrics.append({'id': candidate.id if candidate else None, 'metric_code': code,
                    'label': DEFINITIONS[code][0], 'definition': DEFINITIONS[code][1],
                    'value': format(candidate.value, 'f') if candidate and candidate.value is not None else None,
                    'unit': candidate.unit if candidate else 'VND',
                    'status': candidate.status if candidate else 'missing_or_ambiguous',
                    'reason': raw.get('reason') or ('not_stored' if not candidate else None), 'evidence': raw})
            histories = {}
            for review in db.scalars(select(CandidateReview).join(Candidate, Candidate.id == CandidateReview.candidate_id)
                    .where(Candidate.extraction_run_id == run_id).order_by(CandidateReview.id)):
                histories.setdefault(review.candidate_id, []).append(serialize(review))
            for metric in metrics:
                history = histories.get(metric['id'], [])
                metric['reviews'] = history
                metric['review'] = history[-1] if history else None
                metric['review_revision'] = history[-1]['id'] if history else 0
                metric['review_status'] = history[-1]['decision'] if history else metric['status']
                # Tách số máy trích khỏi số đang dùng để correction không làm mất kết quả và bằng chứng ban đầu.
                metric['extracted_value'] = metric['value']
                if history and history[-1]['corrected_value'] is not None:
                    metric['value'] = history[-1]['corrected_value']
                metric['value_origin'] = 'human_review_correction' if history and history[-1]['corrected_value'] is not None else 'machine_extraction'
                metric['correction_reason'] = next((r['change']['reason'] for r in reversed(history) if r.get('change') and r['change']['after'] == metric['value']), None)
                metric['approved_value'] = metric['value'] if metric['review_status'] == 'approved' else None
            source = run.provenance.get('source', version.source)
            summary = self.summary(doc, version, run, {
                'present': sum(m['value'] is not None for m in metrics),
                'pending': sum(m['review_status'] == 'pending_review' for m in metrics),
                'approved': sum(m['review_status'] == 'approved' for m in metrics),
                'rejected': sum(m['review_status'] == 'rejected' for m in metrics),
                'missing': sum(m['value'] is None for m in metrics)})
            dataset_reviews = db.scalars(select(ReportReview).where(ReportReview.extraction_run_id == run_id)
                                         .order_by(ReportReview.id)).all()
            latest_dataset = dataset_reviews[-1] if dataset_reviews else None
            # Quyết định chỉ tiêu mới có thể làm snapshot duyệt bộ hết hiệu lực dù lịch sử duyệt bộ vẫn tồn tại.
            dataset_approved = effective_report_review(latest_dataset, {str(m['id']): m['review_revision'] for m in metrics})
            statements = read_statements(run_id, self.sessions)
            rdp_confirmation = None
            method = run.provenance.get('processing', {}).get('cash_flow_method')
            if dataset_approved and source.get('source_format') == 'rdp_json_tables':
                confirmation = db.scalar(select(AuditEvent).where(
                    AuditEvent.entity_id == run_id, AuditEvent.event_type == 'rdp_source_confirmed',
                    AuditEvent.payload['report_review_id'].as_integer() == latest_dataset.id))
                dataset_approved = confirmation is not None and confirmation.payload.get('source_sha256') == source.get('sha256')
                if dataset_approved:
                    from backend.extraction.rdp import reviewed_context
                    rdp_confirmation = confirmation.payload
                    method = rdp_confirmation['cash_flow_method']
                    reviewed_context(statements, method)
            from backend.extraction.statements import line_unit_kind, validate_statement_periods, metric_period_issue
            for statement in statements:
                for line in statement['lines']:
                    # Phân loại đơn vị là metadata suy ra từ nhãn. Áp quy tắc
                    # hiện tại cả khi đọc lượt cũ, không sửa ô nguồn hay duyệt.
                    if source.get('source_format') != 'pdf':
                        line['unit_kind'] = line_unit_kind(line['label'])
                    line['reviewed_cells'] = [latest_dataset.cell_corrections.get(f'{statement["key"]}:{line["position"]}:{i}', {}).get('value', value) if dataset_approved else value for i, value in enumerate(line['cells'])]
                statement['review_status'] = ('not_applicable' if statement['metadata'].get('applicable') is False
                                              else 'approved' if dataset_approved else 'source_unreviewed')
            statements, period_checks = validate_statement_periods(
                statements, method, reviewed=dataset_approved)
            if rdp_confirmation:
                from backend.extraction.rdp import confirmed_candidate_period
                for metric in metrics:
                    metric['evidence'] = confirmed_candidate_period(metric['evidence'], statements, doc.fiscal_year)
            for metric in metrics:
                metric['analysis_reason'] = 'inconsistent_statement_period' if metric_period_issue(metric, period_checks) else None
            # Chỉ trả thông tin nguồn cần thiết, không trả thông tin đăng nhập hay đường dẫn tùy ý trên máy.
            public_source = {k: source.get(k) for k in ['url', 'final_url', 'catalog_url', 'published_at',
                'retrieved_at', 'acquisition_mode', 'context_status', 'context', 'sha256']}
            if source.get('source_format') == 'rdp_json_tables':
                from backend.collection.rdp import disclosure_page_url
                public_source['disclosure_url'] = disclosure_page_url(source.get('selected_record_id'))
                public_source['operator_confirmation'] = rdp_confirmation
            public_source['attachment_sha256'] = summary['attachment_sha256']
            return {**summary, 'source': public_source, 'metrics': metrics,
                    'processing': {**{k: run.provenance.get('processing', {}).get(k) for k in
                        ['present_count', 'validation_status', 'cash_flow_method', 'balance_checks', 'statement_counts',
                         'all_pages_processed', 'extraction_method', 'primary_ready', 'layout_errors', 'eps_note_facts']},
                        'period_checks': period_checks, 'cash_flow_method': method},
                    'has_attachment': bool(source.get('attachment')),
                    'dataset_approved': dataset_approved,
                    'dataset_review': serialize(latest_dataset) if latest_dataset else None,
                    'dataset_reviews': [serialize(r) for r in dataset_reviews],
                    'statements': statements}

    def source_file(self, run_id, attachment=False):
        """Chỉ lấy nguồn đã ghi nhận trong vùng dữ liệu gốc và kiểm hash trước khi trả file."""
        with self.sessions() as db:
            run = db.get(ExtractionRun, run_id)
            if run is None:
                raise LookupError('Không tìm thấy lượt xử lý.')
            version = db.get(DocumentVersion, run.document_version_id)
            source = run.provenance.get('source', version.source)
            selected_attachment = (source.get('attachment') or {}) if attachment else {}
            if attachment and not selected_attachment:
                raise LookupError('Không có PDF đính kèm cho bản nguồn này.')
            path = self.workspace / (selected_attachment.get('path') or version.path)
            digest = selected_attachment.get('sha256') or version.sha256
        return verified_file(path, self.workspace / 'data/raw', digest)


# Chặn đọc file ngoài raw hoặc file đã đổi hash trước khi trả chứng từ cho trình duyệt.
def verified_file(path, raw_root, digest):
    path, root = Path(path).resolve(), Path(raw_root).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise LookupError('Tệp nguồn không còn trong kho dữ liệu.')
    with path.open('rb') as stream:
        actual_digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if actual_digest != digest:
        raise ValueError('Hash tệp nguồn không khớp bản đã lưu; không cung cấp tệp thay đổi.')
    if path.suffix.lower() not in {'.pdf', '.json'}:
        raise ValueError('Định dạng nguồn không được hỗ trợ.')
    return path


def export_csv(report, approved_only=False):
    """Xuất số Decimal chính xác dạng chuỗi, kèm trạng thái và truy vết, giữ cả chỉ tiêu thiếu."""
    stream = StringIO(newline='')
    fields = ['ticker', 'fiscal_year', 'scope', 'run_id', 'source_sha256', 'metric_code', 'label',
              'value', 'extracted_value', 'value_origin', 'unit', 'status', 'review_status', 'correction_reason', 'reviewer', 'review_reason', 'reason', 'period_kind', 'period_start', 'period_end', 'as_of_date',
              'raw_value', 'raw_unit', 'pdf_page', 'statement_key', 'row_code', 'columns', 'source_url']
    writer = csv.DictWriter(stream, fields)
    writer.writeheader()
    for metric in report['metrics']:
        row = metric['evidence']
        proof = row.get('evidence') or {}
        record = {k: report[k] for k in ['ticker', 'fiscal_year', 'scope', 'run_id']}
        record.update({k: metric[k] for k in ['metric_code', 'label', 'value', 'unit', 'status', 'reason']})
        record['value_origin'] = metric.get('value_origin', 'machine_extraction')
        record['extracted_value'] = metric.get('extracted_value', metric['value'])
        record['correction_reason'] = metric.get('correction_reason') or ((metric.get('review') or {}).get('change') or {}).get('reason')
        record.update(review_status=metric.get('review_status', metric['status']),
                      reviewer=(metric.get('review') or {}).get('reviewer'), review_reason=(metric.get('review') or {}).get('reason'))
        if approved_only:
            record['value'] = metric.get('approved_value')
        if metric.get('analysis_reason'):
            record['value'] = None
            record['reason'] = metric['analysis_reason']
        record.update({k: row.get(k) for k in ['period_kind', 'period_start', 'period_end', 'as_of_date']})
        record.update({k: proof.get(k) for k in ['raw_value', 'raw_unit', 'statement_key', 'row_code']})
        record.update(source_sha256=report['sha256'], source_url=report['source'].get('url'),
                      pdf_page=proof['pdf_page_index'] + 1 if proof.get('pdf_page_index') is not None else None,
                      columns=' | '.join(c.get('label', '') for c in proof.get('columns', []) if isinstance(c, dict)))
        if approved_only and metric.get('review_status') != 'approved':
            record['raw_value'] = None
            record['extracted_value'] = None
        # Nhãn nguồn có thể chứa công thức bảng tính; tab/xuống dòng đầu ô cũng mở được công thức.
        # Chỉ thêm tiền tố cho trường chữ, giữ nguyên chuỗi số tiền âm.
        for key in ['ticker', 'scope', 'label', 'reason', 'columns', 'reviewer', 'review_reason', 'correction_reason']:
            if isinstance(record.get(key), str) and record[key].startswith(('=', '+', '-', '@', '\t', '\r')):
                record[key] = "'" + record[key]
        writer.writerow(record)
    return '\ufeff' + stream.getvalue()
