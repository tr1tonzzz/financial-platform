"""Chỉ tái sử dụng cache xử lý khi đầu vào, code và môi trường chạy không đổi."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path


# Kết quả kiểm cache gồm cờ được dùng lại và mã lý do để runner giải thích quyết định.
@dataclass(frozen=True)
class CacheDecision:
    reusable: bool
    reason: str


# Đối chiếu file với hash đã ghi và chặn đường dẫn thoát khỏi vùng xử lý, kể cả qua liên kết tượng trưng.
def verified_file(workspace, work, relative, digest):
    path = (workspace/relative).resolve()
    return path.is_relative_to(work.resolve()) and path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest


# Nhận thư mục xử lý cùng danh tính code/model/môi trường hiện tại và chỉ cho dùng lại detection khi toàn bộ bằng chứng còn hợp lệ.
def detection_cache(work, workspace, code_sha256, model_hashes, packages, dpi=180):
    work, workspace = Path(work), Path(workspace)
    try:
        # Đọc nguồn và nhật ký detection đã lưu để đối chiếu với lần chạy hiện tại.
        source = json.loads((work/'source.json').read_text(encoding='utf-8'))
        run = json.loads((work/'detection/run.json').read_text(encoding='utf-8'))
        # Lượt có file kết quả nhưng chưa kết thúc hoặc đã lỗi vẫn không phải cache hoàn chỉnh.
        if not run.get('finished_at') or run.get('error'):
            return CacheDecision(False, 'unfinished_or_failed_detection')
        if run.get('pdf_sha256') != source['sha256'] or run.get('pdf_pages') != source['pdf_pages']:
            return CacheDecision(False, 'different_document')
        # Cùng PDF chưa đủ vì đổi code, model, môi trường hoặc độ phân giải có thể làm vùng chữ thay đổi.
        if run.get('detector_code_sha256') != code_sha256 or run.get('model_files_sha256') != model_hashes or run.get('packages') != packages or run.get('dpi') != dpi:
            return CacheDecision(False, 'different_code_model_or_runtime')
        # Phải phủ mọi trang từ chỉ số 0, không chỉ các trang đã tìm thấy sáu chỉ tiêu.
        if {p['pdf_page_index'] for p in run['pages']} != set(range(source['pdf_pages'])):
            return CacheDecision(False, 'incomplete_page_coverage')
        for index in range(source['pdf_pages']):
            # Kiểm từng trang để phát hiện metadata trộn từ tài liệu khác hoặc ảnh/crop bị mất và bị sửa.
            page = json.loads((work/'detection'/f'page-{index+1:03}.json').read_text(encoding='utf-8'))
            if page['document_sha256'] != source['sha256'] or page['pdf_page_index'] != index:
                return CacheDecision(False, 'different_page_identity')
            if not verified_file(workspace, work, page['image'], page['image_sha256']):
                return CacheDecision(False, 'missing_or_modified_page_image')
            if any(not verified_file(workspace, work, e['crop_path'], e['crop_sha256']) for e in page['entries']):
                return CacheDecision(False, 'missing_or_modified_crop')
        # Chỉ trả được dùng lại sau khi toàn bộ trang và file bằng chứng đã qua kiểm tra.
        return CacheDecision(True, 'complete_same_inputs_code_model_runtime_and_files')
    except (OSError, ValueError, KeyError, TypeError):
        # Cache thiếu hoặc hỏng khiến bước detection phải chạy lại, không được mặc định chấp nhận metadata cũ.
        return CacheDecision(False, 'missing_or_invalid_cache_metadata')


# Kiểm danh tính nhận diện ở cấp trang; bên gọi vẫn phải kiểm hash từng crop trước khi dùng lại text.
def recognition_cache_matches(page, document_sha256, model_sha256, config_sha256, code_sha256, packages):
    return (page.get('document_sha256') == document_sha256
            and page.get('recognizer_model_sha256') == model_sha256
            and page.get('config_sha256') == config_sha256
            and page.get('recognizer_code_sha256') == code_sha256
            and page.get('runtime_packages') == packages)
