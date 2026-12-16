"""Lưu, liệt kê, đọc và xóa nhận định gắn với một lần phân tích/so sánh tài chính.

Mỗi bản lưu thuộc đúng một tài khoản; mọi truy vấn lọc theo chủ sở hữu để tài khoản
khác không đọc, xuất hoặc xóa được. Bản lưu chỉ giữ tham chiếu bản dữ liệu và số đã tính,
không sửa dữ liệu nguồn hoặc quyết định duyệt.
"""
from sqlalchemy import select

from .models import SavedAnalysis
from .reviews import ReviewConflict

KINDS = {'analysis', 'comparison'}
NOTE_LIMIT = 5000


def _tickers(payload):
    return sorted({series['ticker'] for series in payload.get('series', [])})


def summary(row):
    """Thông tin đủ để chọn bản lưu trong danh sách, không kèm toàn bộ số liệu."""
    years = row.payload.get('years') or []
    return {'id': row.id, 'kind': row.kind, 'tickers': row.tickers, 'snapshot_id': row.snapshot_id,
            'mode': row.payload.get('mode'), 'baseline': row.payload.get('baseline'),
            'years': [years[0], years[-1]] if years else [], 'note': row.note,
            'created_at': row.created_at.isoformat()}


def save_analysis(sessions, selection, payload, note, owner_username):
    if payload.get('kind') not in KINDS or not payload.get('snapshot_id') or len(note) > NOTE_LIMIT:
        raise ValueError('Bối cảnh lưu phân tích không hợp lệ')
    if not note.strip():
        raise ValueError('Nhập nhận định hoặc câu hỏi trước khi lưu')
    with sessions.begin() as db:
        row = SavedAnalysis(owner_username=owner_username.casefold(), kind=payload['kind'],
                            tickers=_tickers(payload), selection=selection, snapshot_id=payload['snapshot_id'],
                            payload=payload, note=note)
        db.add(row)
        db.flush()
        return summary(row)


def list_analyses(sessions, owner_username, ticker):
    """50 bản mới nhất của tài khoản có chứa doanh nghiệp `ticker` (kể cả trong so sánh)."""
    with sessions() as db:
        rows = db.scalars(select(SavedAnalysis).where(
            SavedAnalysis.owner_username == owner_username.casefold(),
            SavedAnalysis.tickers.contains([ticker.upper()])
        ).order_by(SavedAnalysis.id.desc()).limit(50)).all()
        return [summary(row) for row in rows]


def read_analysis(sessions, analysis_id, owner_username):
    with sessions() as db:
        row = db.scalar(select(SavedAnalysis).where(
            SavedAnalysis.id == analysis_id, SavedAnalysis.owner_username == owner_username.casefold()))
        if row is None:
            raise LookupError('Không tìm thấy nhận định đã lưu')
        return {**summary(row), 'selection': row.selection, 'analysis': row.payload}


def delete_analysis(sessions, analysis_id, expected_snapshot, owner_username):
    """Xóa đúng bản đã chọn; khóa hàng để hai yêu cầu xóa đồng thời không cùng báo thành công."""
    with sessions.begin() as db:
        row = db.scalar(select(SavedAnalysis).where(
            SavedAnalysis.id == analysis_id, SavedAnalysis.owner_username == owner_username.casefold()
        ).with_for_update())
        if row is None:
            raise LookupError('Không tìm thấy nhận định đã lưu')
        if row.snapshot_id != expected_snapshot:
            raise ReviewConflict('Bản lưu không khớp với bản đã chọn; tải lại danh sách trước khi xóa')
        db.delete(row)
        return {'deleted_id': analysis_id}


def current_status(saved, recomputed):
    """So snapshot lúc lưu với kết quả tính lại từ cùng lựa chọn.

    `recomputed` là None khi không tính lại được (bản dữ liệu đã bị xóa, lựa chọn không còn hợp lệ).
    Đổi công thức được tách khỏi đổi số liệu để người dùng biết nên đọc lại phần nào.
    """
    if recomputed is None:
        return {'status': 'unavailable', 'reason': 'selection_unavailable'}
    if recomputed['snapshot_id'] == saved['snapshot_id']:
        return {'status': 'unchanged', 'reason': None}
    if recomputed.get('formula_version') != saved.get('formula_version'):
        return {'status': 'changed', 'reason': 'formula_changed'}
    return {'status': 'changed', 'reason': 'data_changed'}
