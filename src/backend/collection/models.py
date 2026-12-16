"""Đích báo cáo được yêu cầu và quy tắc nhận diện đính kèm SSC; chưa là xác minh nội dung PDF."""
from dataclasses import dataclass
import re
import unicodedata


MIN_FISCAL_YEAR = 1900
MAX_FISCAL_YEAR = 2100
MIN_DIVIDEND_YEAR = 2000
FINANCIAL_TICKER_PATTERN = r'[A-Z0-9]{1,12}'
DIVIDEND_TICKER_PATTERN = r'[A-Z][A-Z0-9]{1,11}'
# Các nguồn chưa đọc đủ hoặc chưa được cấu hình không phải một lần thu đầy đủ.
# not_needed/not_requested là phạm vi chủ động bỏ qua, không thuộc tập lỗi này.
INCOMPLETE_SOURCE_STATUSES = frozenset({'incomplete', 'primary_incomplete', 'not_configured'})


# Mang mã lỗi nghiệp vụ và chi tiết để lưu lý do thất bại mà không phải đoán từ thông báo.
class CollectionError(Exception):
    def __init__(self, code, message, details=None):
        super().__init__(message)
        self.code, self.details = code, details or {}


@dataclass(frozen=True)
class CompanyQuery:
    """Mã doanh nghiệp dùng tra danh mục khi chưa chọn kỳ báo cáo."""
    ticker: str

    def __post_init__(self):
        if not re.fullmatch(FINANCIAL_TICKER_PATTERN, self.ticker):
            raise ValueError('Mã chứng khoán không hợp lệ')


# Khai báo báo cáo đích để dùng chung khi tìm SSC và kiểm nội dung PDF nhập thủ công.
@dataclass(frozen=True)
class ReportTarget:
    ticker: str
    year: int
    period: str = 'annual'
    scope: str = 'consolidated'
    assurance: str = 'audited'
    language: str = 'vi'

    # Từ chối mã/năm sai hoặc loại báo cáo ngoài hợp đồng năm, hợp nhất, kiểm toán và tiếng Việt.
    def __post_init__(self):
        if (not re.fullmatch(FINANCIAL_TICKER_PATTERN, self.ticker)
                or type(self.year) is not int or not MIN_FISCAL_YEAR <= self.year <= MAX_FISCAL_YEAR):
            raise ValueError('Mã chứng khoán hoặc năm không hợp lệ')
        if (self.period != 'annual' or self.scope != 'consolidated'
                or self.assurance not in {'audited', 'unknown', 'unreviewed', 'reviewed', 'ambiguous'}
                or self.language != 'vi'):
            raise ValueError('Chỉ hỗ trợ BCTC năm hợp nhất tiếng Việt')


# Bỏ khác biệt dấu và khoảng trắng để so nhãn nguồn, không thay đổi text gốc được lưu.
def fold(text):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFD', text.lower())
                           if not unicodedata.combining(c)).replace('đ', 'd').split())


# Phân biệt kiểm toán, soát xét và chưa kiểm toán, giữ trạng thái mơ hồ khi có dấu hiệu xung đột.
def assurance(text):
    text = re.sub(r'[-_]+', ' ', fold(text))
    # Negation must be checked before positive words: "chưa được kiểm toán"
    # and "not yet audited" still contain the positive audit label.
    negative = (r'\b(?:chua|khong)(?:\s+(?:duoc|qua|thuc hien))*\s+(?:kiem toan|soat xet)\b'
                r'|\b(?:unaudited|unreviewed)\b'
                r'|\b(?:non|not(?:\s+yet)?)\s+(?:audited|reviewed)\b')
    if re.search(negative, text):
        return 'unreviewed'
    audit = bool(re.search(r'\b(?:kiem toan|audited)\b', text))
    review = bool(re.search(r'\b(?:soat xet|reviewed)\b', text))
    return 'ambiguous' if audit and review else 'audited' if audit else 'reviewed' if review else 'unknown'
