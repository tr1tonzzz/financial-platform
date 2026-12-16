"""Ghi kết quả từ code và bảo vệ các bản nguồn bất biến theo hash."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


# Ghi JSON UTF-8 với thứ tự khóa ổn định qua cơ chế file tạm để hạn chế kết quả dở dang.
def write_json(path, value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode('utf-8')
    atomic_write(Path(path), data)


# Ghi đủ dữ liệu vào file tạm cùng thư mục rồi thay file đích để tránh lộ bản đang ghi dở.
def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        # Đặt file tạm cùng thư mục để thao tác replace không phải di chuyển qua hệ thống file khác.
        with NamedTemporaryFile(dir=path.parent, suffix='.part', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        # File tạm đã được đổi tên khi thành công; khi lỗi vẫn cần xóa phần ghi dở còn lại.
        if temporary:
            temporary.unlink(missing_ok=True)


def save_source(path, data):
    """Không ghi đè bản gốc khi nhập lại; từ chối nội dung đã bị sửa tại đường dẫn theo hash."""
    path = Path(path)
    if path.exists():
        if path.read_bytes() != data:
            from .collection.models import CollectionError
            raise CollectionError('source_hash_mismatch', 'Bản nguồn đã lưu bị thay đổi')
        return
    atomic_write(path, data)
