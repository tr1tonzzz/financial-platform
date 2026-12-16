"""Nghiệp vụ cổ tức: phân tích, đọc đầu vào và giữ snapshot lịch sử.

API dùng các hàm công khai này; chi tiết xử lý nằm trong module cùng nhóm.
Import package không truy cập nguồn, database hoặc nạp model OCR.
"""
from .analysis import (analyze_dividends, dividend_requirements,
                       saved_analysis_compatibility, timeline_source_checks)
from .financial import basic_eps, outflow

__all__ = ['analyze_dividends', 'dividend_requirements', 'saved_analysis_compatibility',
           'timeline_source_checks', 'basic_eps', 'outflow']
