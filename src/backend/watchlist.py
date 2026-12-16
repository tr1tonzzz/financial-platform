"""UC6: đối chiếu phiên bản và lịch sự kiện từ nguồn đã có, không sàng lọc."""
from datetime import date
from decimal import localcontext

from backend.analytics import facts, number, result
from backend.metrics import DEFINITIONS
from backend.dividends.events import resolve_events
from backend.financial_derivations import statement_source_kind


def compare_versions(before, after, mode='approved'):
    if mode not in {'approved', 'preview'}:
        raise ValueError('Chế độ đối chiếu không hợp lệ')
    if before['run_id'] == after['run_id']:
        raise ValueError('Chọn hai phiên bản khác nhau')
    if any(before[key] != after[key] for key in ['ticker', 'fiscal_year', 'scope']):
        raise ValueError('Chỉ đối chiếu hai bản cùng doanh nghiệp, năm và phạm vi')
    if before['scope'] != 'consolidated':
        raise ValueError('Luồng hiện tại chỉ đối chiếu BCTC hợp nhất')
    if any(statement_source_kind(r) != 'ssc_table' for r in [before, after]):
        raise ValueError('Luồng chính đối chiếu hai bộ bảng SSC')
    left, right = facts(before, mode), facts(after, mode)
    rows = []
    with localcontext() as context:
        context.prec = 64
        for code in left:
            old, new = left[code], right[code]
            delta = result(number(new['value'])-number(old['value'])) if old['value'] is not None and new['value'] is not None else result(reason='unavailable_operands')
            rows.append({'code': code, 'label': DEFINITIONS[code][0], 'before': old, 'after': new,
                         'delta': delta, 'changed': old['value'] != new['value'] or old['reason'] != new['reason']})
    def identity(report):
        return {k: report.get(k) for k in ['run_id', 'sha256', 'created_at', 'published_at', 'dataset_approved']}
    return {'ticker': before['ticker'], 'year': before['fiscal_year'], 'mode': mode,
            'before': identity(before), 'after': identity(after), 'rows': rows,
            'source_changed': before['sha256'] != after['sha256'],
            'limitation': 'Chênh lệch giữa hai bản được chọn không tự chứng minh báo cáo điều chỉnh hoặc thay thế. Bản chưa duyệt không kế thừa quyết định của bản trước.'}


def calendar_events(ledger):
    """Ngày quyền và lịch dự kiến không phải ngày thực trả hoặc ngày họp.

    Dùng cùng resolver với UC-F05, giữ sự kiện hủy/sửa để xem lại nguồn;
    mốc CafeF giữ tham chiếu riêng, không chuyển thành dữ kiện VSDC.
    """
    if ledger is None:
        return []
    book = resolve_events(ledger)
    by_id = {n['notice_id']: n for n in book['timeline']}
    events = []
    for notice in book['timeline']:
        for field, label in [('record_date', 'Ngày đăng ký cuối cùng'), ('ex_date', 'Ngày không hưởng quyền'),
                             ('scheduled_payment_date', 'Lịch thanh toán dự kiến')]:
            observed = notice.get(field)
            if not observed:
                continue
            try:
                date.fromisoformat(observed)
            except (ValueError, TypeError):
                continue
            source = notice.get('ex_date_source') if field == 'ex_date' and notice.get('ex_date_source') else notice.get('source')
            if not source or not source.get('url') or not source.get('sha256'):
                continue
            amendments = notice.get('payment_schedule_amendments', []) if field == 'scheduled_payment_date' else notice.get('revision_notice_ids', [])
            events.append({'id': f"{ledger['id']}:{notice['notice_id']}:{field}", 'ticker': ledger['payload']['ticker'],
                'notice_id': notice['notice_id'], 'collection_id': ledger['id'], 'kind': field,
                'date': observed, 'label': label, 'title': notice.get('title', ''),
                'status': notice['effective_status'], 'review_status': notice['review_status'],
                'source': source, 'amendment_sources': [by_id[i]['source'] for i in amendments if i in by_id],
                'profit_years': sorted({c['profit_year'] for c in notice.get('components', [])}),
                'meeting_record_only': notice['kind'] == 'shareholder_meeting' and field == 'record_date',
                'pending_amendments': [n['notice_id'] for n in book['pending_amendments']],
                'original_date': notice.get('original_scheduled_payment_date') if field == 'scheduled_payment_date' else None,
                'as_of': ledger['payload']['as_of']})
    return sorted(events, key=lambda e: (e['date'], e['ticker'], e['id']))
