"""Xóa một lượt trích xuất, giữ tài liệu dùng chung và các file nguồn."""
from datetime import datetime
from decimal import Decimal
from sqlalchemy import delete, select, inspect
from .models import (AuditEvent, DocumentVersion, Candidate, CandidateReview, ExtractionRun,
                     FinancialStatement, ReportReview, StatementLine)
from .reviews import ReviewConflict


# Kiểm xác nhận theo revision và xóa run cùng dữ liệu phụ thuộc trong một giao dịch, giữ nguồn dùng chung.
def delete_run(sessions, run_id, expected_revisions, expected_dataset_revision, actor='system'):
    if not isinstance(actor, str) or not actor.strip() or len(actor) > 120:
        raise ValueError('Người thực hiện không hợp lệ')
    with sessions.begin() as db:
        # Dùng cùng thứ tự khóa với thao tác duyệt.
        # Chỉ kiểm lịch sử sau khi khóa hết các chỉ tiêu để quyết định ghi đồng thời không bị xóa khi chưa được xác nhận.
        run = db.scalar(select(ExtractionRun).where(ExtractionRun.id == run_id).with_for_update())
        if run is None:
            raise LookupError('Không tìm thấy lượt xử lý.')
        candidates = db.scalars(select(Candidate).where(Candidate.extraction_run_id == run_id)
                               .order_by(Candidate.id).with_for_update()).all()
        candidate_ids = [candidate.id for candidate in candidates]
        revisions = {str(candidate_id): 0 for candidate_id in candidate_ids}
        candidate_reviews = db.scalars(select(CandidateReview).where(CandidateReview.candidate_id.in_(candidate_ids))
                                       .order_by(CandidateReview.id)).all()
        for review in candidate_reviews:
            revisions[str(review.candidate_id)] = review.id
        dataset_revision = db.scalar(select(ReportReview.id).where(ReportReview.extraction_run_id == run_id)
                                     .order_by(ReportReview.id.desc()).limit(1)) or 0
        if revisions != expected_revisions or dataset_revision != expected_dataset_revision:
            raise ReviewConflict('Lượt xử lý đã có thay đổi. Đóng và mở lại xác nhận trước khi xóa.')

        def snapshot(row):
            # Preserve exact numeric strings and timestamps; JSON never rounds money through float.
            return {column.key: value.isoformat() if isinstance(value, datetime)
                    else str(value) if isinstance(value, Decimal) else value
                    for column in inspect(row).mapper.column_attrs
                    for value in [getattr(row, column.key)]}

        report_reviews = db.scalars(select(ReportReview).where(ReportReview.extraction_run_id == run_id)
                                   .order_by(ReportReview.id)).all()
        tables = db.scalars(select(FinancialStatement).where(FinancialStatement.extraction_run_id == run_id)).all()
        lines = db.scalars(select(StatementLine).where(StatementLine.statement_id.in_([t.id for t in tables]))).all()
        db.add(AuditEvent(event_type='extraction_run_deleted', entity_id=run_id, actor=actor,
                         payload={'run': snapshot(run),
                                  'source': snapshot(db.get(DocumentVersion, run.document_version_id)),
                                  'candidates': [snapshot(r) for r in candidates],
                                  'candidate_reviews': [snapshot(r) for r in candidate_reviews],
                                  'report_reviews': [snapshot(r) for r in report_reviews],
                                  'statements': [snapshot(r) for r in tables],
                                  'statement_lines': [snapshot(r) for r in lines]}))
        # Audit and deletion share one transaction: neither may succeed without the other.
        db.flush()
        statement_ids = select(FinancialStatement.id).where(FinancialStatement.extraction_run_id == run_id)
        # Khóa ngoại hiện không tự xóa dây chuyền.
        # Xóa các dòng phụ thuộc trước trong cùng giao dịch; giữ Document, DocumentVersion và mọi file trên ổ đĩa.
        db.execute(delete(ReportReview).where(ReportReview.extraction_run_id == run_id))
        db.execute(delete(CandidateReview).where(CandidateReview.candidate_id.in_(candidate_ids)))
        db.execute(delete(StatementLine).where(StatementLine.statement_id.in_(statement_ids)))
        db.execute(delete(FinancialStatement).where(FinancialStatement.extraction_run_id == run_id))
        db.execute(delete(Candidate).where(Candidate.extraction_run_id == run_id))
        db.delete(run)
    return {'deleted_run_id': run_id}
