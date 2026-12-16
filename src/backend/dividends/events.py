"""Sổ sự kiện hiệu lực dùng chung cho duyệt và phân tích cổ tức.

Thông báo là chứng từ, không phải đơn vị cộng tiền. Một đợt có thể có nhiều
bản sửa; một thông báo có thể phân phối cho nhiều năm lợi nhuận.
"""
from decimal import Decimal
from copy import deepcopy
from backend.analytics import result
from .review import basis_evidence_candidates
from .review import (
    financial_revisions, payment_updates, reviewed_amendments, review_suggestions,
)
from backend.extraction.dividends import cash_blockers
from .basis import free_share_factor, share_event_effect

CASH_KINDS = frozenset({'cash_dividend', 'mixed'})
SHARE_KINDS = frozenset({'free_share_issue', 'mixed', 'share_registration',
                         'share_credit', 'rights_issue', 'unsupported_corporate_action'})


def source_changes(current, previous):
    """So sánh chứng từ/số trích để tập trung đối chiếu; không kế thừa duyệt."""
    fields = ('ticker', 'kind', 'published_date', 'record_date', 'scheduled_payment_date',
              'ex_date', 'ex_date_source', 'vsdc_ex_date', 'components', 'share_ratio', 'share_change', 'share_distributions', 'reasons')
    old = {n['notice_id']: n for n in previous['payload']['notices']}
    approvals = approved_ids(previous)
    def field_value(notice, key):
        value = notice.get(key)
        if key == 'share_distributions' and value is None and notice['kind'] not in SHARE_KINDS:
            return {'schema_version': 1, 'items': []}
        return value
    def same(left, right):
        return (left.get('source', {}).get('sha256') == right.get('source', {}).get('sha256')
                and all(field_value(left, k) == field_value(right, k) for k in fields))
    new = {n['notice_id']: n for n in current['notices']}
    return {'previous_collection_id': previous['id'],
            'unchanged_notice_ids': sorted(i for i in new if i in old and i in approvals and same(new[i], old[i])),
            'changed_notice_ids': sorted(i for i in new if i in old and not same(new[i], old[i])),
            'unreviewed_notice_ids': sorted(i for i in new if i in old and i not in approvals and same(new[i], old[i])),
            'added_notice_ids': sorted(set(new) - set(old)), 'removed_notice_ids': sorted(set(old) - set(new))}


def approved_ids(ledger):
    review = ledger.get('review') or {}
    if review.get('decision') != 'approved':
        return set()
    resolution = review.get('resolution') or {}
    # Quyết định cũ vẫn đọc được, không sửa hoặc cấp quyền cho lần thu mới.
    return set(resolution.get('notice_ids', [n['notice_id'] for n in ledger['payload']['notices']]))


def resolve_events(ledger):
    """Áp revision có bằng chứng lên một bản nhìn; không ghi đè nguồn gốc."""
    payload = ledger['payload']
    review = ledger.get('review') or {}
    resolution = review.get('resolution', {}) if review.get('decision') == 'approved' else {}
    resolved, canceled = reviewed_amendments(payload, resolution)
    automatic = {i: s for i, s in review_suggestions(payload).items()
                 if i not in resolved and i not in canceled and s['target_id'] not in canceled
                 and s['target_id'] and s['suggested_action'] == 'metadata_only'}
    resolved.update(automatic)
    revisions, effective = financial_revisions(payload, resolved, canceled)
    resolved.update(revisions)
    notices = [effective.get(n['notice_id'], n) for n in payload['notices']]
    if (payload.get('data_source_policy') or {}).get('mode') == 'fixed_field_sources':
        # Bản đính chính có thể đổi số tiền/ngày ĐKCC nên phải ghép lại CafeF
        # theo dữ kiện hiệu lực. Chỉ sửa bản nhìn, giữ nguyên ledger trong DB.
        from backend.extraction.market_events import apply_market_dates, prepare_market_dates
        observed = {**payload, 'notices': deepcopy(notices),
                    'market_event_supplement': deepcopy(payload.get('market_event_supplement') or {})}
        prepare_market_dates(observed)
        apply_market_dates(observed)
        notices = observed['notices']
    schedules, dates = payment_updates({**payload, 'notices': notices}, resolved, canceled)
    resolved.update(schedules)
    approvals = approved_ids(ledger)
    timeline = []
    for notice in notices:
        i = notice['notice_id']
        dependencies = {i, *notice.get('revision_notice_ids', []),
                        *(a for a, update in schedules.items() if update['target_id'] == i)}
        timeline.append({**notice,
            'share_effect': share_event_effect(notice),
            'effective_reasons': [r for r in notice.get('reasons', []) if r != 'unresolved_amendment' or i not in resolved],
            'effective_status': ('canceled' if i in canceled else 'metadata_change_verified' if i in automatic else
                                 'payment_change_verified' if i in schedules else 'revision_verified' if i in revisions else
                                 'resolved_amendment' if i in resolved else notice['parse_status']),
            'review_status': 'approved' if dependencies <= approvals else
                             'rejected' if review.get('decision') == 'rejected' else 'pending_review',
            'original_scheduled_payment_date': notice.get('scheduled_payment_date'),
            'scheduled_payment_date': dates.get(i, notice.get('scheduled_payment_date')),
            'payment_schedule_amendments': [a for a, update in schedules.items() if update['target_id'] == i]})
    active = [n for n in timeline if n['notice_id'] not in canceled]
    return {'timeline': timeline, 'active': active, 'canceled': canceled, 'resolved': resolved,
            'metadata_amendments': automatic, 'revision_amendments': revisions, 'payment_amendments': schedules,
            'pending_amendments': [n for n in active if n['kind'] == 'amendment' and n['notice_id'] not in resolved]}


def cash_components(notices, year):
    return [{**c, 'event_id': f"{n.get('ticker', '')}:{n['notice_id']}:{year}",
             'notice_id': n['notice_id'], 'record_date': n.get('record_date'),
             'ex_date': n.get('ex_date'), 'scheduled_payment_date': n.get('scheduled_payment_date'),
             'ex_date_source': n.get('ex_date_source'),
             'review_status': n.get('review_status', 'pending_review'), 'source': n['source'],
             'revision_notice_ids': n.get('revision_notice_ids', []), 'revision_sources': n.get('revision_sources', [])}
            for n in notices if n['kind'] in CASH_KINDS for c in n['components'] if c['profit_year'] == year]


def cash_conflicts(components):
    by_record = {}
    for c in components:
        if c['record_date']:
            by_record.setdefault((c['profit_year'], c['record_date']), set()).add(c['notice_id'])
    return sorted({i for group in by_record.values() if len(group) > 1 for i in group})


def review_plan(payload, resolution=None):
    """Duyệt số trích độc lập với độ đủ năm và cơ sở tính tỷ số.

    Các mục chưa đủ dữ liệu được liệt kê trước thao tác duyệt theo lô;
    chúng không được âm thầm duyệt hoặc làm mất các khoản hợp lệ khác.
    """
    book = resolve_events({'payload': payload, 'review': {'decision': 'approved', 'resolution': resolution or {}}})
    conflicts = set(cash_conflicts([c for year in range(payload['start_year'], payload['end_year'] + 1)
                                    for c in cash_components(book['active'], year)]))
    eligible, excluded = [], []
    stock_conflicts = share_distribution_conflicts(book['active'])
    for n in book['timeline']:
        reasons = []
        if n['kind'] == 'shareholder_meeting':
            continue
        if n['kind'] in CASH_KINDS:
            reasons.extend(sorted(cash_blockers(n)))
        elif n['kind'] == 'free_share_issue':
            reasons.extend(r for r in n.get('reasons', []) if r != 'missing_confirmed_basis_effective_date')
            if free_share_factor((n.get('share_ratio') or {}).get('factor')) is None:
                reasons.append('unresolved_share_ratio')
            if n['notice_id'] in stock_conflicts:
                reasons.append('conflicting_share_distribution_notices')
        elif n['kind'] == 'amendment' and n['notice_id'] not in book['resolved']:
            reasons.append('unresolved_amendment')
        elif n['kind'] == 'unsupported_corporate_action':
            reasons.append('unsupported_corporate_action')
        if n['notice_id'] in conflicts:
            reasons.append('conflicting_cash_notices')
        if reasons:
            excluded.append({'notice_id': n['notice_id'], 'title': n.get('title', ''), 'reasons': sorted(set(reasons))})
        else:
            eligible.append(n['notice_id'])
    return {'notice_ids': sorted(eligible), 'excluded': excluded,
            'notice_count': len(eligible), 'years': list(range(payload['start_year'], payload['end_year'] + 1))}


def share_distribution_conflicts(notices):
    groups = {}
    for notice in notices:
        if not notice.get('record_date'):
            continue
        for item in (notice.get('share_distributions') or {}).get('items', []):
            key = (item['distribution_kind'], item['profit_year'], notice['record_date'])
            groups.setdefault(key, set()).add(notice['notice_id'])
    return {identifier for group in groups.values() if len(group) > 1 for identifier in group}

def analyze_share_distributions(book, payload, years, mode):
    missing, all_items = [], []
    links = basis_evidence_candidates(book['active'], payload['ticker'], payload['as_of'])
    by_id = {n['notice_id']: n for n in book['active']}
    for notice in book['active']:
        if notice['kind'] not in {'free_share_issue', 'mixed', 'rights_issue'}:
            continue
        extracted = notice.get('share_distributions')
        if not isinstance(extracted, dict) or extracted.get('schema_version') != 1:
            missing.append(notice['notice_id'])
            continue
        for position, fact in enumerate(extracted['items']):
            approval = notice.get('review_status')
            eligible = approval != 'rejected' if mode == 'preview' else approval == 'approved'
            reasons = [*fact['reasons'], *(r for r in notice.get('reasons', [])
                                         if r in {'missing_security_identity', 'missing_published_date'})]
            for amendment in book['pending_amendments']:
                targets = [n['notice_id'] for n in book['active']
                           if n.get('published_date') in amendment.get('reference_dates', [])]
                if not targets or notice['notice_id'] in targets:
                    reasons.append('unresolved_amendment')
            if not eligible:
                reasons.insert(0, 'rejected' if approval == 'rejected' else 'not_approved')
            ratio = fact.get('ratio')
            ratio_blockers = [r for r in reasons if r != 'missing_stock_dividend_profit_year']
            percent = result(Decimal(ratio['percent']), status='preview' if mode == 'preview' else 'available') if ratio and not ratio_blockers else result(reason=ratio_blockers[0] if ratio_blockers else 'unresolved_share_ratio')
            if ratio:
                percent.update(unit='percent', formula='additional_shares / old_shares * 100',
                               inputs={key: ratio[key] for key in ['old_shares', 'additional_shares']},
                               evidence={'source_texts': ratio['source_texts'], 'source': notice['source']})
            completions = [c for c in links.get(notice['notice_id'], [])
                           if mode == 'preview' and by_id[c['notice_id']].get('review_status') != 'rejected'
                           or mode == 'approved' and by_id[c['notice_id']].get('review_status') == 'approved']
            dates = {key: sorted({c[key] for c in completions if c.get(key)}) for key in ['credit_date', 'trading_date']}
            conflicted = any(len(values) > 1 for values in dates.values()) or any(c['status'] == 'inconsistent_dates' for c in completions)
            all_items.append({**fact, 'id': f"{notice['notice_id']}:{position}", 'notice_id': notice['notice_id'],
                'title': notice.get('title'), 'ratio_percent': percent,
                'review_status': approval, 'reasons': sorted(set(reasons)), 'source': notice['source'],
                'published_date': notice.get('published_date'), 'record_date': notice.get('record_date'),
                'ex_date': notice.get('ex_date'), 'revision_notice_ids': notice.get('revision_notice_ids', []),
                'revision_sources': notice.get('revision_sources', []),
                # Cùng ĐKCC là ứng viên đối chiếu, chưa là quan hệ được duyệt.
                # Không biến việc duyệt hai thông báo riêng thành duyệt phép ghép.
                'credit_date': notice.get('credit_date'), 'trading_date': notice.get('trading_date'),
                'completion_status': 'conflicting' if conflicted else 'candidate' if completions else 'unavailable',
                'completion_evidence': completions})
    conflicts = share_distribution_conflicts(book['active'])
    for item in all_items:
        if item['notice_id'] in conflicts:
            item['ratio_percent'] = result(reason='conflicting_share_distribution_notices')
            item['reasons'] = sorted(set([*item['reasons'], 'conflicting_share_distribution_notices']))
    rows = {}
    for year in years:
        items = [i for i in all_items if i['distribution_kind'] == 'stock_dividend' and i['profit_year'] == year]
        reason = (None if any(i['ratio_percent']['value'] is not None for i in items) else
                  items[0]['ratio_percent']['reason'] if items else
                  'share_distribution_reparse_required' if missing else 'no_stock_dividend_notice_not_zero')
        rows[year] = {'items': items, 'status': ('available' if all(i['ratio_percent']['value'] is not None for i in items)
                                              else 'partial') if reason is None else 'unavailable', 'reason': reason,
                      'scope': 'observed_installments', 'annual_total_percent': None}
    selected = [i for i in all_items if i['profit_year'] in years or
                i['profit_year'] is None and (i['distribution_kind'] == 'stock_dividend' or not i.get('record_date')
                                             or int(i['record_date'][:4]) in years)]
    return {'years': rows, 'events': sorted(selected, key=lambda i: (i.get('record_date') or '', i['id'])),
            'missing_extraction_notice_ids': sorted(missing)}
