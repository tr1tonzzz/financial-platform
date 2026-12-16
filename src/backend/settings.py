"""Cấu hình rõ đường dẫn chạy; import module này không mở file hoặc kết nối."""
from dataclasses import dataclass
import json
import os
from pathlib import Path


# Gom đường dẫn của một cấu hình chạy để các bước dùng cùng workspace, interpreter và model.
@dataclass(frozen=True)
class PipelineSettings:
    workspace: Path
    detector_python: Path
    inference_python: Path
    paddle_model_dir: Path
    detector_lock: Path
    vietocr_config: Path
    vietocr_lock: Path
    vietocr_weights: Path
    database_env: Path
    source_registry: Path

    # Chỉ cho đọc hoặc dọn thư mục con của vùng xử lý, không cho thao tác nhầm toàn bộ runtime.
    def processing_directory(self, path):
        resolved = Path(path).resolve()
        root = (self.workspace / 'runtime/processing').resolve()
        if resolved == root or not resolved.is_relative_to(root):
            raise ValueError('Processing directory must be inside configured workspace/runtime/processing')
        return resolved


# Đọc JSON được chỉ định, kiểm đủ tên trường và quy đổi đường dẫn theo base_dir của cấu hình.
def load_settings(profile):
    profile = Path(profile).resolve()
    values = json.loads(profile.read_text(encoding='utf-8'))
    base = (profile.parent / values.pop('base_dir', '.')).resolve()
    expected = set(PipelineSettings.__dataclass_fields__)
    if set(values) != expected:
        raise ValueError(f'Runtime profile fields must be {sorted(expected)}')
    paths = {}
    for key, value in values.items():
        path = base / Path(value).expanduser()
        # File thực thi trong virtualenv POSIX là liên kết tượng trưng tới trình thông dịch gốc.
        # Phân giải liên kết cuối này sẽ làm mất ngữ cảnh virtualenv/site-packages.
        paths[key] = Path(os.path.abspath(path)) if key.endswith('_python') else path.resolve()
    return PipelineSettings(**paths)
