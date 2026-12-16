from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class IndustryCatalog(Base):
    __tablename__ = 'industry_catalog'
    __table_args__ = (CheckConstraint('id = 1'),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    revision: Mapped[int]
    groups: Mapped[list | None] = mapped_column(JSONB)


class UserAccount(Base):
    """Registered investor credentials; operator accounts remain explicitly provisioned."""
    __tablename__ = 'user_accounts'
    username: Mapped[str] = mapped_column(String(120), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(300), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default='investor')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class RevokedSession(Base):
    """Signed sessions explicitly logged out, retained until their original expiry."""
    __tablename__ = 'revoked_sessions'
    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class AuditEvent(Base):
    """Independent evidence survives removal of operational rows; no cascade foreign keys."""
    __tablename__ = 'audit_events'
    id: Mapped[int] = mapped_column(primary_key=True)
    event_type: Mapped[str] = mapped_column(String(60))
    entity_id: Mapped[int] = mapped_column(Integer, index=True)
    actor: Mapped[str] = mapped_column(String(120))
    payload: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


# Một báo cáo nghiệp vụ được nhận diện theo doanh nghiệp, năm và phạm vi, có thể có nhiều phiên bản nguồn.
class Document(Base):
    __tablename__ = 'documents'
    __table_args__ = (UniqueConstraint('ticker', 'fiscal_year', 'scope'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(12))
    fiscal_year: Mapped[int] = mapped_column(Integer)
    scope: Mapped[str] = mapped_column(String(30))


# Một nội dung nguồn theo SHA-256, giữ đường dẫn và provenance riêng với các lượt trích.
class DocumentVersion(Base):
    __tablename__ = 'document_versions'
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey('documents.id'))
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    path: Mapped[str] = mapped_column(String(500))
    source: Mapped[dict] = mapped_column(JSONB)


# Một bộ kết quả xử lý theo hash đầu vào, liên kết phiên bản nguồn và các quy tắc đã dùng.
class ExtractionRun(Base):
    __tablename__ = 'extraction_runs'
    id: Mapped[int] = mapped_column(primary_key=True)
    document_version_id: Mapped[int] = mapped_column(ForeignKey('document_versions.id'))
    input_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    pipeline: Mapped[str] = mapped_column(String(100))
    provenance: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


# Giữ số máy trích và bằng chứng gốc; quyết định duyệt hoặc số sửa được lưu ở bảng lịch sử riêng.
class Candidate(Base):
    __tablename__ = 'candidates'
    __table_args__ = (UniqueConstraint('extraction_run_id', 'metric_code'),
                     CheckConstraint("status IN ('pending_review','missing_or_ambiguous')"),
                     CheckConstraint("(status='pending_review' AND value IS NOT NULL) OR (status='missing_or_ambiguous' AND value IS NULL)"))
    id: Mapped[int] = mapped_column(primary_key=True)
    extraction_run_id: Mapped[int] = mapped_column(ForeignKey('extraction_runs.id'))
    metric_code: Mapped[str] = mapped_column(String(60))
    value: Mapped[Decimal | None] = mapped_column(Numeric(30, 0), nullable=True)
    unit: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(30))
    evidence: Mapped[dict] = mapped_column(JSONB)


# Giữ tiêu đề và ngữ cảnh cột của bảng SSC để xem lại đúng cấu trúc nguồn.
class FinancialStatement(Base):
    __tablename__ = 'financial_statements'
    __table_args__ = (UniqueConstraint('extraction_run_id', 'statement_key'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    extraction_run_id: Mapped[int] = mapped_column(ForeignKey('extraction_runs.id'))
    statement_key: Mapped[str] = mapped_column(String(30))
    statement_type: Mapped[str] = mapped_column(String(40))
    headers: Mapped[list] = mapped_column(JSONB)
    columns: Mapped[list] = mapped_column(JSONB)
    context: Mapped[dict] = mapped_column(JSONB)


# Lưu dòng nguồn theo vị trí để phân biệt cả các dòng trùng mã hoặc không có mã.
class StatementLine(Base):
    __tablename__ = 'statement_lines'
    __table_args__ = (UniqueConstraint('statement_id', 'position'),
                     CheckConstraint('position >= 0'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    statement_id: Mapped[int] = mapped_column(ForeignKey('financial_statements.id'))
    position: Mapped[int] = mapped_column(Integer)
    row_code: Mapped[str] = mapped_column(String(30))
    label: Mapped[str] = mapped_column(String(1000))
    evidence: Mapped[dict] = mapped_column(JSONB)


class CandidateReview(Base):
    """Thêm quyết định duyệt thành dòng lịch sử mới; giữ nguyên số máy trích và thông tin truy vết."""
    __tablename__ = 'candidate_reviews'
    __table_args__ = (CheckConstraint("decision IN ('approved','rejected')"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey('candidates.id'))
    corrected_value: Mapped[Decimal | None] = mapped_column(Numeric(30, 0), nullable=True)
    change: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    decision: Mapped[str] = mapped_column(String(20))
    reviewer: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(String(2000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class ReportReview(Base):
    """Quyết định duyệt một bộ kết quả trích xuất cố định cùng phiên bản duyệt của các chỉ tiêu."""
    __tablename__ = 'report_reviews'
    __table_args__ = (CheckConstraint("decision = 'approved'"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    extraction_run_id: Mapped[int] = mapped_column(ForeignKey('extraction_runs.id'), index=True)
    decision: Mapped[str] = mapped_column(String(20))
    reviewer: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(String(2000))
    cell_corrections: Mapped[dict] = mapped_column(JSONB, default=dict, server_default='{}')
    candidate_revisions: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class DividendCollection(Base):
    """Một quan sát bất biến đủ provenance; thu lại không làm mất bản và quyết định trước."""
    __tablename__ = 'dividend_collections'
    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(12), index=True)
    input_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    payload: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class DividendReview(Base):
    __tablename__ = 'dividend_reviews'
    __table_args__ = (CheckConstraint("decision IN ('approved','rejected')"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    collection_id: Mapped[int] = mapped_column(ForeignKey('dividend_collections.id'))
    decision: Mapped[str] = mapped_column(String(20))
    reviewer: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(String(2000))
    resolution: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class DividendAnalysis(Base):
    __tablename__ = 'dividend_analyses'
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_username: Mapped[str] = mapped_column(String(120), index=True)
    snapshot_id: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSONB)
    note: Mapped[str] = mapped_column(String(5000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class SavedAnalysis(Base):
    """Lần phân tích/so sánh tài chính người dùng lưu kèm nhận định.

    `payload` giữ nguyên số tại lúc lưu; `selection` là yêu cầu đã dùng để tính lại và
    biết số liệu, duyệt hoặc công thức đã đổi hay chưa khi mở lại.
    """
    __tablename__ = 'saved_analyses'
    __table_args__ = (CheckConstraint("kind IN ('analysis','comparison')"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_username: Mapped[str] = mapped_column(String(120), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    tickers: Mapped[list] = mapped_column(JSONB)
    selection: Mapped[dict] = mapped_column(JSONB)
    snapshot_id: Mapped[str] = mapped_column(String(64))
    # json giữ thứ tự khóa (thứ tự hàng chỉ tiêu); jsonb sẽ sắp xếp lại.
    payload: Mapped[dict] = mapped_column(JSON)
    note: Mapped[str] = mapped_column(String(5000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class WatchedCompany(Base):
    """Danh sách do người dùng chọn; bỏ theo dõi không xóa dữ liệu nguồn."""
    __tablename__ = 'watched_companies'
    owner_username: Mapped[str] = mapped_column(String(120), primary_key=True)
    ticker: Mapped[str] = mapped_column(String(12), primary_key=True)
    company_name: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class DisclosureObservation(Base):
    """Giữ từng lần đọc danh mục, kể cả lỗi; không coi bản mới là bản thay thế."""
    __tablename__ = 'disclosure_observations'
    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(12), index=True)
    payload: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
