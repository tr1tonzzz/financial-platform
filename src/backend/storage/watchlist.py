"""Lưu danh sách tự chọn, quan sát nguồn và trả bản nhìn UC6."""
import json
from pathlib import Path
from sqlalchemy import select, delete
from sqlalchemy.dialects.postgresql import insert

from backend.collection.models import CompanyQuery
from backend.collection.ssc import record_id
from backend.storage.models import WatchedCompany, DisclosureObservation
from backend.storage.statements import read_verified
from backend.watchlist import calendar_events


def add_company(sessions, ticker, company_name, owner_username='__legacy__'):
    ticker = ticker.strip().upper()
    CompanyQuery(ticker)
    if not owner_username.strip() or len(owner_username) > 120:
        raise ValueError('Tài khoản theo dõi không hợp lệ')
    owner_username = owner_username.casefold()
    if not company_name.strip() or len(company_name) > 500:
        raise ValueError('Chưa xác định tên doanh nghiệp từ nguồn')
    with sessions.begin() as db:
        # Idempotent khi hai tab thêm cùng mã; không thay ngày bắt đầu theo dõi.
        from datetime import datetime, timezone
        db.execute(insert(WatchedCompany).values(owner_username=owner_username, ticker=ticker,
            company_name=company_name.strip(), created_at=datetime.now(timezone.utc))
            .on_conflict_do_nothing(index_elements=['owner_username', 'ticker']))
    return ticker


def remove_company(sessions, ticker, owner_username='__legacy__'):
    CompanyQuery(ticker)
    with sessions.begin() as db:
        db.execute(delete(WatchedCompany).where(WatchedCompany.ticker == ticker,
                                                WatchedCompany.owner_username == owner_username.casefold()))
    # Quan sát công bố, BCTC, quyết định duyệt và bản phân tích đều được giữ.
    return {'ticker': ticker, 'removed': True}


def require_company(sessions, ticker, owner_username=None):
    CompanyQuery(ticker)
    with sessions() as db:
        query = select(WatchedCompany).where(WatchedCompany.ticker == ticker)
        if owner_username is not None:
            query = query.where(WatchedCompany.owner_username == owner_username.casefold())
        row = db.scalar(query.limit(1))
        if row is None:
            raise LookupError('Doanh nghiệp chưa thuộc danh sách theo dõi')
        return {'ticker': row.ticker, 'company_name': row.company_name, 'created_at': row.created_at.isoformat()}


def store_observation(sessions, workspace, payload):
    """Chỉ lưu quan sát có raw/snapshot đúng hash và độ phủ từng danh mục."""
    require_company(sessions, payload['ticker'])
    root = Path(workspace)/('data/raw/rdp/watchlist' if payload.get('provider') == 'ssc_rdp' else 'data/raw/ssc/watchlist')
    ref = payload['source']
    raw = json.loads(read_verified(Path(workspace)/ref['path'], root, ref['sha256']))
    if raw != {k: v for k, v in payload.items() if k != 'source'} or raw.get('schema_version') != 1:
        raise ValueError('Quan sát công bố không khớp nguồn')
    sections = raw['requested_sections']
    catalogs = raw['catalogs']
    observed_sections = [c['section'] for c in catalogs]
    if (not sections or len(sections) != len(set(sections)) or len(observed_sections) != len(set(observed_sections))
            or any(s not in sections for s in observed_sections)):
        raise ValueError('Nhóm quan sát công bố không khớp cấu hình')
    for catalog in catalogs:
        records = [r for r in raw['records'] if r['section'] == catalog['section']]
        if (not catalog['complete'] or catalog['pages_visited'] != catalog['expected_pages']
                or catalog['record_count'] != len(records) or len({r['record_id'] for r in records}) != len(records)
                or len(catalog['snapshots']) != catalog['expected_pages']):
            raise ValueError('Danh mục quan sát chưa đủ độ phủ')
        for snapshot in catalog['snapshots']:
            read_verified(Path(workspace)/snapshot['path'], root, snapshot['sha256'])
    if any(r['ticker'] != raw['ticker'] or len(r['cells']) != 8 or r['cells'][2] != raw['ticker'] or r['record_id'] != ('rdp-'+r['cells'][0] if raw.get('provider') == 'ssc_rdp' else record_id(r))
           or any(r[key] != r['cells'][index] for key, index in [('report_type', 3), ('company_name', 4), ('summary', 5), ('published_at', 6)])
           for r in raw['records']):
        raise ValueError('Tin công bố không khớp doanh nghiệp hoặc dấu vân tay nguồn')
    complete = not raw['errors'] and set(observed_sections) == set(sections)
    if raw['status'] != ('complete' if complete else 'incomplete'):
        raise ValueError('Trạng thái quan sát không khớp độ phủ')
    with sessions.begin() as db:
        # Khóa dòng danh sách cùng transaction: thao tác bỏ theo dõi không
        # đua với ghi quan sát; lịch sử trước vẫn độc lập khi bỏ theo dõi.
        if db.scalar(select(WatchedCompany).where(WatchedCompany.ticker == raw['ticker'])
                     .with_for_update().limit(1)) is None:
            raise LookupError('Doanh nghiệp đã được bỏ theo dõi trong lúc cập nhật')
        row = DisclosureObservation(ticker=raw['ticker'], payload=payload)
        db.add(row); db.flush()
        return row.id


def disclosure_view(rows):
    latest = rows[0] if rows else None
    complete = [r for r in rows if r.payload['status'] == 'complete']
    current = complete[0] if complete else None
    # Chỉ so hai lần đọc đủ cùng phạm vi; đổi nhóm nguồn là một mốc mới.
    previous = next((r for r in complete[1:] if current and
                     r.payload['requested_sections'] == current.payload['requested_sections']), None)
    def index(row):
        return {(r['section'], r['record_id']): r for r in row.payload['records']} if row else {}
    old, new = index(previous), index(current)
    records = [{**r, 'newly_observed': previous is not None and key not in old} for key, r in new.items()]
    def day(record):
        from datetime import datetime
        try: return datetime.strptime(record['published_at'], '%d/%m/%Y').date().isoformat()
        except ValueError: return ''
    records.sort(key=lambda r: (day(r), r['record_id']), reverse=True)
    return {'observation_id': current.id if current else None,
            'observed_at': current.payload['retrieved_at'] if current else None,
            'previous_observed_at': previous.payload['retrieved_at'] if previous else None,
            'baseline': current is not None and previous is None,
            'status': latest.payload['status'] if latest else 'not_collected',
            'errors': latest.payload['errors'] if latest else [],
            'requested_sections': current.payload['requested_sections'] if current else [],
            'records': records, 'new_count': sum(r['newly_observed'] for r in records),
            'not_seen_count': len(set(old)-set(new)) if previous else 0,
            'latest_attempt_at': latest.payload['retrieved_at'] if latest else None}


def workspace(sessions, reader, owner_username):
    from backend.storage.dividends import read_collection
    with sessions() as db:
        companies = db.scalars(select(WatchedCompany).where(
                                    WatchedCompany.owner_username == owner_username.casefold())
                                .order_by(WatchedCompany.ticker)).all()
        watched = {c.ticker for c in companies}
        observations = db.scalars(select(DisclosureObservation).where(DisclosureObservation.ticker.in_(watched))
                                  .order_by(DisclosureObservation.id.desc())).all() if watched else []
        data, events = [], []
        for company in companies:
            ledger = read_collection(db, company.ticker)
            events.extend(calendar_events(ledger))
            data.append({'ticker': company.ticker, 'company_name': company.company_name,
                'created_at': company.created_at.isoformat(),
                'disclosures': disclosure_view([r for r in observations if r.ticker == company.ticker]),
                'dividend_collection_id': ledger['id'] if ledger else None,
                'dividend_as_of': ledger['payload']['as_of'] if ledger else None})
    reports = [r for r in reader.reports() if r['ticker'] in watched and
               (r['pipeline'] == 'ssc_html_statements_v1'
                or r['pipeline'] == 'rdp_json_statements_v1' and r['dataset_approved'])]
    return {'companies': data, 'events': sorted(events, key=lambda e: (e['date'], e['ticker'], e['id'])), 'reports': reports}
