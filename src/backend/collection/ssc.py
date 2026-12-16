"""Hằng số và định danh để đọc lại dữ liệu SSC/ADF đã thu trước khi chuyển sang SSC RDP.

Collector ADF cũ đã ngừng; module chỉ giữ phần storage còn dùng để kiểm và đọc lại nguồn lịch sử.
"""
import hashlib
import json

# Tab bảng BCTC trên biểu mẫu SSC/ADF và loại báo cáo tương ứng.
TABS = {'BCDKT': 'balance_sheet', 'KQKD': 'income_statement',
        'LCTT-TT': 'cash_flow_direct', 'LCTT-GT': 'cash_flow_indirect'}

# Hash mã collector ADF đã sinh các nguồn lịch sử; storage chỉ nhận nguồn có đúng hash này.
LEGACY_COLLECTOR_SHA256 = '430564bf8b4e5ebd32c5b67ba4b89079e7851b84036c77cc563e49c1c3c6ff38'


def record_id(record):
    """Dấu vân tay tin không phụ thuộc STT/trang; đổi trích yếu phải tìm lại và chọn lại."""
    encoded = json.dumps(record['cells'][1:], ensure_ascii=False, sort_keys=True, indent=2).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()
