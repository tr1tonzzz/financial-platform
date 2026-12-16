"""Read-only validation of historical CafeF snapshots; never performs network I/O."""
from copy import deepcopy
import hashlib
from pathlib import Path
from backend.extraction import market_events
from backend.dividends.sources import legacy_dividend_source_policy as dividend_source_policy


def validate_supplement(payload, workspace):
    """Đọc lại raw và ghép lại trước ghi DB; không tin ngày được điền vào JSON."""
    if payload.get('data_source_policy') and payload['data_source_policy'] != dividend_source_policy():
        raise ValueError('Quy tắc nguồn của lần bổ sung không khớp phiên bản được hỗ trợ')
    result = payload.get('market_event_supplement')
    if not result or result.get('status') != 'collected':
        if ((payload.get('data_source_policy') or {}).get('mode') == 'fixed_field_sources'
                and any(n.get('ex_date') for n in payload['notices'])):
            raise ValueError('Ngày GDKHQ cần nguồn CafeF đã thu; không lấy VSDC thay thế')
        if any((n.get('ex_date_source') or {}).get('provider') == 'cafef' for n in payload['notices']):
            raise ValueError('Ngày quyền CafeF thiếu bộ nguồn bổ sung hợp lệ')
        return
    ref = result['source']
    path = (Path(workspace)/ref['path']).resolve()
    root = (Path(workspace)/'data/raw/cafef').resolve()
    refs = {(r['url'], r['sha256']) for r in payload['provenance']}
    if (not path.is_relative_to(root) or path.suffix != '.html' or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != ref['sha256']
            or (ref['url'], ref['sha256']) not in refs):
        raise ValueError('Nguồn bổ sung CafeF thiếu hoặc hash không khớp')
    events = [e for e in market_events.parse_history(path.read_bytes(), payload['ticker'])
              if f'{payload["start_year"]-1}-01-01' <= e['date'] <= payload['as_of']]
    if events != result['events']:
        raise ValueError('Sự kiện CafeF không khớp nội dung raw')
    expected = deepcopy(payload)
    market_events.apply_market_dates(expected)
    for old, new in zip(payload['notices'], expected['notices'], strict=True):
        if (old.get('ex_date'), old.get('ex_date_source')) != (new.get('ex_date'), new.get('ex_date_source')):
            raise ValueError('Ngày quyền CafeF không khớp phép đối chiếu nguồn')
    if payload.get('data_source_policy'):
        for field in ['linked_notice_ids', 'unresolved_notice_ids', 'conflicts']:
            if result.get(field) != expected['market_event_supplement'].get(field):
                raise ValueError('Tổng hợp ghép CafeF không khớp phép đối chiếu nguồn')
        # Ngày quan sát VSDC được giữ riêng để đối chiếu, không làm nguồn thay thế.
        # Kiểm lại raw để không tin giá trị đối chiếu tự điền trong payload.
        from backend.collection.html import Document
        from backend.extraction.dividends import parse_notice
        for notice in payload['notices']:
            if (notice.get('ex_date_source') or {}).get('provider') != 'cafef' or not notice.get('source'):
                continue
            official = next((ref for ref in payload['provenance'] if
                (ref['url'], ref['sha256']) == (notice['source']['url'], notice['source']['sha256'])), None)
            if official is None:
                raise ValueError('Không xác minh được nguồn VSDC trước khi bổ sung CafeF')
            official_path = (Path(workspace)/official['path']).resolve()
            if (not official_path.is_relative_to((Path(workspace)/'data/raw/vsdc').resolve())
                    or hashlib.sha256(official_path.read_bytes()).hexdigest() != official['sha256']):
                raise ValueError('Không xác minh được nguồn VSDC trước khi bổ sung CafeF')
            parsed = parse_notice(Document(official_path.read_bytes()).root, payload['ticker'])
            if notice.get('vsdc_ex_date') != parsed.get('ex_date'):
                raise ValueError('Ngày đối chiếu VSDC không khớp chứng từ gốc')
