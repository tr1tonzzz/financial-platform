"""Hợp đồng dữ liệu frontend gửi lên API; nghiệp vụ vẫn kiểm tiếp ở tầng storage/phân tích."""
from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator

from backend.collection.models import MIN_FISCAL_YEAR, MAX_FISCAL_YEAR, MIN_DIVIDEND_YEAR


# Hợp đồng số sửa từ frontend; nghiệp vụ kiểm tiếp chuỗi tiền và lý do trước khi lưu.
class CorrectionRequest(BaseModel):
    value: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=2000)


class CellCorrectionRequest(CorrectionRequest):
    statement_key: str = Field(min_length=1, max_length=30)
    row_position: int = Field(ge=0)
    column_position: int = Field(ge=0)


class ReviewerRequest(BaseModel):
    reviewer: str = Field(min_length=1, max_length=120)

    @field_validator('reviewer')
    @classmethod
    def reviewer_must_not_be_blank(cls, value):
        if not value.strip():
            raise ValueError('Người duyệt không được để trống')
        return value


# Duyệt một chỉ tiêu kèm revision để phát hiện quyết định phát sinh từ tab hoặc người dùng khác.
class ReviewRequest(ReviewerRequest):
    decision: Literal['approved', 'rejected']
    reason: str = Field(min_length=1, max_length=2000)
    expected_revision: int = Field(ge=0)
    correction: CorrectionRequest | None = None


# Yêu cầu duyệt đủ sáu chỉ tiêu, mỗi ID đi kèm revision mà giao diện đã đọc.
class CoreMetricsReviewRequest(ReviewerRequest):
    reason: str = Field(min_length=1, max_length=2000)
    expected_revisions: dict[str, int] = Field(min_length=6, max_length=6)
    corrections: dict[str, CorrectionRequest] = Field(default_factory=dict, max_length=6)


# Mở rộng yêu cầu duyệt sáu bằng sửa chỉ tiêu và sửa ô cho thao tác duyệt bộ dữ liệu.
class ReportReviewRequest(CoreMetricsReviewRequest):
    cell_corrections: list[CellCorrectionRequest] = Field(default_factory=list, max_length=2000)
    confirm_rdp_source: bool = False


# Chỉ cho chọn hành động đã hỗ trợ, runner kiểm thêm tổ hợp ticker/year hoặc run_id.
class JobRequest(BaseModel):
    action: Literal['collect', 'normalize', 'collect-dividends', 'refresh-watch']
    ticker: str | None = None
    year: int | None = None
    run_id: int | None = None
    record_id: str | None = Field(default=None, pattern=r"^(?:[a-f0-9]{64}|rdp-[1-9][0-9]{0,18})$")
    end_year: int | None = Field(default=None, ge=MIN_DIVIDEND_YEAR, le=MAX_FISCAL_YEAR)
    as_of: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')


class AnalyticsRequest(BaseModel):
    run_ids: list[int] = Field(min_length=0, max_length=100)
    mode: Literal['approved', 'preview'] = 'approved'
    kind: Literal['analysis', 'comparison', 'dividend'] = 'analysis'
    baseline: str | None = None
    dividend_collection_id: int | None = Field(default=None, gt=0)
    start_year: int | None = Field(default=None, ge=MIN_FISCAL_YEAR, le=MAX_FISCAL_YEAR)
    end_year: int | None = Field(default=None, ge=MIN_FISCAL_YEAR, le=MAX_FISCAL_YEAR)
    reference_date: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')
    # Giá cổ phiếu do người dùng nhập (đồng, số nguyên dương) để tính lợi suất cổ tức.
    reference_price_vnd: str | None = Field(default=None, pattern=r'^[1-9]\d{0,11}$')
    source_policy: Literal['selected', 'ssc_first', 'ssc_only'] = 'selected'
    comparison_group: str | None = Field(default=None, pattern=r'^[a-z][a-z0-9-]{0,39}$')

    @model_validator(mode='after')
    def require_source(self):
        if not self.run_ids and (self.kind != 'dividend' or self.dividend_collection_id is None):
            raise ValueError('Chọn BCTC hoặc bộ nguồn cổ tức để phân tích')
        if any(identifier <= 0 for identifier in self.run_ids):
            raise ValueError('Định danh BCTC phải là số dương')
        if self.reference_price_vnd is not None and self.kind != 'dividend':
            raise ValueError('Giá cổ phiếu chỉ dùng cho phân tích cổ tức')
        return self

    def analyze_arguments(self):
        """Tham số cho ReportReader.analyze: bỏ tùy chọn không dùng để lớp đọc áp dụng mặc định.

        Hai năm chỉ bỏ khi cùng trống; thiếu một năm vẫn được gửi để lớp đọc báo lỗi chọn giai đoạn.
        """
        omitted = {name for name in ('comparison_group', 'reference_date', 'dividend_collection_id', 'reference_price_vnd')
                   if getattr(self, name) is None}
        if self.source_policy == 'selected':
            omitted.add('source_policy')
        if self.start_year is None and self.end_year is None:
            omitted |= {'start_year', 'end_year'}
        return self.model_dump(exclude=omitted)


class DividendPdfLink(BaseModel):
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    target_notice_id: str = Field(min_length=1, max_length=120)


class DividendReviewRequest(ReviewerRequest):
    expected_revision: int = Field(ge=0)
    decision: Literal['approved', 'rejected']
    reason: str = Field(min_length=1, max_length=2000)
    resolution: dict = Field(default_factory=dict)
    review_scope: Literal['selected', 'all'] = 'selected'


# Dùng chung cho lưu phân tích cổ tức và nhận định phân tích/so sánh: server tính lại
# `selection` và chỉ lưu khi snapshot khớp với kết quả người dùng đang xem.
class SaveAnalysisRequest(BaseModel):
    selection: AnalyticsRequest
    expected_snapshot: str = Field(pattern=r'^[a-f0-9]{64}$')
    note: str = Field(default='', max_length=5000)



# Giả định nhập theo đồng (số nguyên); CAPEX và khoản phân phối là số chi dương như G02.
class CashScenario(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    cfo: str = Field(pattern=r'^-?\d{1,20}$')
    capex: str = Field(pattern=r'^\d{1,20}$')
    distribution: str = Field(pattern=r'^\d{1,20}$')


class CashScenarioRequest(BaseModel):
    scenarios: list[CashScenario] = Field(min_length=1, max_length=4)

class DeleteSavedAnalysisRequest(BaseModel):
    expected_snapshot: str = Field(pattern=r'^[a-f0-9]{64}$')


# Mang revision chỉ tiêu và duyệt bộ để chặn xóa từ màn hình xác nhận đã cũ.
class DeleteRunRequest(BaseModel):
    expected_revisions: dict[str, int] = Field(max_length=6)
    expected_dataset_revision: int = Field(ge=0)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=500)


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=1, max_length=500)


class IndustryGroupRequest(BaseModel):
    id: str = Field(pattern=r'^[a-z][a-z0-9-]{0,39}$')
    label: str = Field(min_length=1, max_length=120)
    note: str = Field(min_length=1, max_length=500)
    tickers: list[str] = Field(min_length=1, max_length=20)


class IndustryCatalogRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    groups: list[IndustryGroupRequest] = Field(max_length=100)
