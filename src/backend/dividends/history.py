"""UC5 lịch sử/quyền/basis/payout từ ledger VSDC và đầu vào EPS có nguồn."""
from datetime import date
from decimal import Decimal, localcontext
import re
from backend.analytics import changes, result
from .review import annual_confirmation
from .events import CASH_KINDS, SHARE_KINDS, resolve_events, cash_components, cash_conflicts
from .basis import payout_basis, reference_basis, normalize_dps, relevant_events
from backend.extraction.dividends import cash_blockers
from backend.extraction.dividend_policy import cash_plan_candidates
from .events import analyze_share_distributions
from backend.extraction.share_distributions import stock_sections, distribution_kind


def stock_dividends_for_year(notices, year):
    """Ngữ cảnh tương thích cho bản cũ, không là số trích CP mới đã duyệt.

    Dùng chung quy tắc phân loại/phạm vi của parser mới. Không bổ sung tỷ
    lệ hoặc chuyển quyết định duyệt cũ sang trường stock_dividends mới.
    """
    found = []
    for notice in notices:
        if notice['kind'] not in {'free_share_issue', 'mixed'}:
            continue
        purpose = (notice.get('source_fields') or {}).get('Lý do mục đích') or notice.get('title', '')
        scopes = stock_sections(notice.get('effective_source_text', notice.get('source_text', '')), purpose)
        if not any(distribution_kind(heading) == 'stock_dividend' and
                   {int(y) for y in re.findall(r'(?<!\d)(20\d{2})(?!\d)', heading)} == {year} for heading, _, _ in scopes):
            continue
        found.append({'notice_id': notice['notice_id'], 'title': notice.get('title'),
                      'share_ratio': notice.get('share_ratio'), 'source': notice.get('source')})
    return found


def analyze_history(ledger, years, mode, earnings=None, reference=None):
    if ledger is None:
        return {'collection': None, 'timeline': [], 'years': [], 'basis_events': [], 'missing': ['missing_dividend_event_ledger']}
    payload = ledger['payload']
    review = ledger.get('review')
    approved = review is not None and review['decision'] == 'approved'
    resolution = review['resolution'] if approved else {}
    eligible = approved or (mode == 'preview' and (review is None or review['decision'] != 'rejected'))
    book = resolve_events(ledger)
    shares = analyze_share_distributions(book, payload, years, mode)
    timeline = book['timeline']
    basis = [{**n, 'confirmed': resolution.get('basis_events', {}).get(n['notice_id'])}
             for n in book['active'] if n['kind'] in SHARE_KINDS]
    cash = [n for n in book['active'] if n['kind'] in CASH_KINDS]
    pending_amendments = book['pending_amendments']
    selected_components = [c for year in years for c in cash_components(cash, year)
                           if mode == 'preview' or c['review_status'] == 'approved']
    anchor = reference_basis(payload, selected_components, reference)
    target = anchor['date']
    preview = mode == 'preview'
    selected_plans = {(fact['profit_year'], fact['evidence_id']): fact for fact in cash_plan_candidates(payload)
                      } if resolution.get('cash_plan_evidence') else {}

    def calculated(value, warnings):
        # Xem thử không cấp quyền duyệt: lưu cả trạng thái và những xác nhận
        # chưa có cùng con số để UI/bản lưu không gọi đó là kết quả chính thức.
        return result(value, status='preview', warnings=warnings) if preview else result(value, **({'warnings': warnings} if warnings else {}))
    out = []
    with localcontext() as context:
        context.prec = 64
        for year in years:
            all_components = cash_components(cash, year)
            pending = sorted({c['notice_id'] for c in all_components if c['review_status'] != 'approved'})
            components = all_components if preview else [c for c in all_components if c['review_status'] == 'approved']
            errors = [n['notice_id'] for n in cash if cash_blockers(n) and (
                not n['components'] or any(c['profit_year'] == year for c in n['components']))]
            unhandled = []
            for n in pending_amendments:
                referenced = [original for original in cash if original['published_date'] in n.get('reference_dates', [])]
                if not referenced or any(c['profit_year'] == year for original in referenced for c in original['components']):
                    unhandled.append(n['notice_id'])
            conflicts = cash_conflicts(all_components)
            # Duyệt một phần không được che lỗi nguồn của cùng năm. Nếu đặt
            # not_approved trước lỗi sửa/hủy/trùng, nhánh lấy phần đã duyệt
            # phía dưới có thể vô tình gỡ cả lỗi nghiệp vụ đang tồn tại.
            reason = ('rejected' if review and review['decision'] == 'rejected' else 'not_approved' if not eligible else
                      'unresolved_notice' if errors else 'unresolved_amendment' if unhandled else
                      'conflicting_cash_notices' if conflicts else
                      'not_approved' if not preview and pending else
                      'no_cash_notice_not_zero' if not components else None)
            observed = sum((Decimal(c['dps_vnd']) for c in components), Decimal(0))
            source_total = sum((Decimal(c['dps_vnd']) for c in all_components), Decimal(0))
            confirmation = annual_confirmation(payload, resolution, year, book['active'])
            zero_policy = confirmation if confirmation and confirmation.get('decision') == 'no_cash_dividend' else None
            in_scope = payload['start_year'] <= year <= payload['end_year']
            if not in_scope:
                reason = 'outside_collection_period'
            zero_confirmed = bool(in_scope and zero_policy and reason == 'no_cash_notice_not_zero'
                                  and payload['catalog_complete'] and payload['pages_visited'] == payload['expected_pages'])
            if zero_confirmed:
                reason = None
            known_reason = None if reason == 'not_approved' and components and eligible else reason
            known = calculated(observed, ['partial_source_review'] if pending and not preview else []) if known_reason is None else result(reason=known_reason)
            catalog_complete = payload['catalog_complete'] and payload['pages_visited'] == payload['expected_pages']
            # Chỉ quyết định cũ dùng xác nhận độ phủ thủ công. Quyết định mới
            # cần chứng từ tổng năm, không tự nâng trạng thái khi duyệt số trích.
            complete = bool(in_scope and catalog_complete and (confirmation is not None or
                            (resolution.get('workflow_version') != 2 and year in resolution.get('complete_years', []))))
            expected_total = ('0' if confirmation and confirmation.get('decision') == 'no_cash_dividend' else
                              confirmation.get('total_dps_vnd') if confirmation else None)
            # Đối chiếu chứng từ năm với toàn bộ số trích nguồn. Phần được
            # phép dùng trong chế độ đã duyệt không phải toàn bộ năm: lấy
            # tổng phần này để so sẽ tạo một chênh lệch giả do chưa duyệt.
            total_conflict = expected_total is not None and source_total != Decimal(expected_total)
            if total_conflict:
                complete = False
            annual_reason = reason or ('annual_total_mismatch' if total_conflict else
                                       'annual_coverage_not_confirmed' if not complete else None)
            annual = calculated(observed, []) if annual_reason is None else result(reason=annual_reason)
            # Độ đầy đủ cả năm là phạm vi kết luận, không là điều kiện của
            # phép tính trên các khoản đã có nguồn. Mâu thuẫn số năm vẫn
            # phải được tra soát; không đổi nhãn để bỏ qua mâu thuẫn đó.
            calculation_reason = known_reason or ('annual_total_mismatch' if total_conflict else None)
            scope = 'confirmed_annual' if complete and annual_reason is None else 'announced_installments'
            reference_dps, used, unresolved_basis = normalize_dps(
                components, basis, payload, resolution, target, calculation_reason, mode, anchor=anchor)
            if zero_confirmed:
                annual = calculated(Decimal(0), [])
                reference_dps = {**calculated(Decimal(0), []), 'basis_method': 'confirmed_zero_cash'}
            warnings = [] if scope == 'confirmed_annual' else ['annual_coverage_not_confirmed']
            if pending and not preview:
                warnings.append('partial_source_review')
            known['calculation_scope'] = scope
            reference_dps.update(calculation_scope=scope,
                                 warnings=list(dict.fromkeys([*reference_dps.get('warnings', []), *warnings])))
            eps = (earnings or {}).get(year, result(reason='missing_basic_eps'))
            # Ngày nhập tay trong review cũ không chứng minh mẫu số EPS. Giữ
            # lịch sử duyệt nhưng không dùng trường đó để mở cổng Payout.
            blockers = [calculation_reason] if calculation_reason else []
            if eps['value'] is None:
                blockers.append(eps['reason'] or 'missing_basic_eps')
            if eps['value'] is not None and Decimal(eps['value']) <= 0:
                blockers.append('nonpositive_denominator')
            matched_basis = payout_basis(ledger, year, eps, components, basis, zero_policy if zero_confirmed else None, mode=mode)
            if matched_basis['reason']:
                blockers.extend(matched_basis.get('blockers', [matched_basis['reason']]))
            payout = (result(reason=blockers[0], blockers=list(dict.fromkeys(blockers))) if blockers else
                      calculated(Decimal(matched_basis.get('numerator_dps', str(observed))) / Decimal(eps['value']) * 100, warnings))
            payout['interpretation'] = (
                'Cổ tức tiền mặt trên cùng cơ sở cổ phiếu cao hơn EPS cơ bản năm. '
                'Đối chiếu thêm lợi nhuận giữ lại và dòng tiền; tỷ lệ này không tự xác định '
                'nguồn tiền chi trả hoặc mức cổ tức năm tới.'
                if payout['value'] is not None and Decimal(payout['value']) > 100 else None)
            previous = out[-1] if out and out[-1]['year'] == year-1 else None
            movement = changes(reference_dps, previous['reference_dps'] if previous else result(), consecutive=previous is not None)
            for cell in movement.values():
                if isinstance(cell, dict):
                    scopes = {scope, previous.get('calculation_scope') if previous else scope}
                    cell['calculation_scope'] = 'confirmed_annual' if scopes == {'confirmed_annual'} else 'announced_installments'
                    cell['warnings'] = sorted(set(warnings + (previous['reference_dps'].get('warnings', []) if previous else [])))
                    if preview and cell.get('value') is not None:
                        cell['status'] = 'preview'
            # Chênh lệch các đợt quan sát không thay cho tăng trưởng cả năm.
            # Giữ phép tính cũ để đối chiếu, chỉ mở chuỗi năm khi cả hai tổng
            # năm và cơ sở quy đổi đều đủ điều kiện; không bắc qua năm thiếu.
            annual_movement = (changes(reference_dps, previous['reference_dps'])
                               if previous and scope == previous['calculation_scope'] == 'confirmed_annual'
                               else {k: result(reason='annual_comparison_not_confirmed' if previous else 'missing_previous_year')
                                     for k in ['delta', 'growth']})
            for cell in annual_movement.values():
                cell['calculation_scope'] = 'confirmed_annual'
                if preview and cell['value'] is not None:
                    cell['status'] = 'preview'
            plans = [p for p in (payload.get('disclosure_evidence') or {}).get('cash_plans', [])
                     if p['profit_year'] == year]
            reviewed_plan = selected_plans.get((year, resolution.get('cash_plan_evidence', {}).get(str(year))))
            targets = {Decimal(p['planned_dps']) for p in plans if p.get('planned_dps') is not None}
            has_other_basis = any(p.get('planned_dps') is None for p in plans)
            plan = (Decimal(reviewed_plan['planned_dps']) if reviewed_plan else
                    next(iter(targets)) if len(targets) == 1 and not has_other_basis else None)
            undated_plan = not reviewed_plan and any(p.get('publication_date_status') == 'unknown' for p in plans)
            basis_unknown = bool(basis)
            if reviewed_plan and basis:
                dates = [c.get('ex_date') or c.get('record_date') for c in components]
                if all(dates):
                    horizon = [reviewed_plan['published_date'], *dates]
                    basis_unknown = bool(relevant_events(basis, min(horizon), max(horizon), payload['ticker']))
            observation_reason = calculation_reason or ('not_approved' if pending and not preview else None)
            comparable = ((preview or reviewed_plan is not None) and plan is not None
                          and observation_reason is None and not basis_unknown and not undated_plan)
            related = [n for n in timeline if n['kind'] in CASH_KINDS
                       and any(c['profit_year'] == year for c in n['components'])
                       and (n['review_status'] == 'approved' or preview and n['review_status'] != 'rejected')]
            changes_seen = {a for n in related for a in n.get('payment_schedule_amendments', [])}
            comparison = {'sources': plans, 'schedule_changes': len(changes_seen),
                          'reviewed_source': reviewed_plan, 'as_of': payload['as_of'],
                          'status': 'preview' if comparable and preview else 'approved' if comparable else 'unavailable',
                          'announced_dps': str(observed) if observation_reason is None else None,
                          'annual_coverage_confirmed': scope == 'confirmed_annual',
                          'canceled_installments': sum(n['effective_status'] == 'canceled' for n in related),
                          'reason': ('Chưa có kế hoạch DPS cố định.' if not plans else
                                     'Kế hoạch có điều khoản theo lợi nhuận, cần đối chiếu bằng cùng cơ sở.' if has_other_basis and not reviewed_plan else
                                     'Các chứng từ ghi kế hoạch khác nhau.' if plan is None else
                                     'Chưa duyệt bằng chứng kế hoạch DPS.' if not preview and not reviewed_plan else
                                     'Chưa xác minh ngày công bố của kế hoạch.' if undated_plan else
                                     'Chưa đối chiếu cơ sở cổ phiếu của kế hoạch.' if basis_unknown else
                                     'Chưa đủ dữ liệu các đợt công bố đã xác nhận.' if observation_reason else
                                     'Kế hoạch bằng 0.' if plan == 0 else None), 'planned_dps': str(plan) if plan is not None else None,
                          'difference': str(observed - plan) if comparable else None,
                          'percent': str(observed * 100 / plan) if comparable and plan > 0 else None}
            out.append({'year': year, 'within_collection_period': in_scope, 'components': components, 'plan_comparison': comparison, 'known_dps': known, 'annual_dps': annual,
                        'stock_dividends': shares['years'][year],
                        'stock_dividend_notices': stock_dividends_for_year(basis, year),
                        'no_cash_policy': zero_policy if zero_confirmed else None,
                        'reference_dps': reference_dps, 'basis_chain': used, 'reference_basis_date': target,
                        'pending_notice_ids': pending, 'unresolved_basis_notice_ids': unresolved_basis,
                        'annual_confirmation': confirmation, 'calculation_scope': scope,
                        'annual_reconciliation': {'source_total_dps': str(source_total),
                            'selected_total_dps': str(observed), 'confirmed_total_dps': expected_total,
                            'status': 'different' if total_conflict else 'matched' if expected_total is not None else 'unavailable'},
                        'annual_coverage': {'status': 'conflicting' if total_conflict else 'confirmed' if complete else 'partial' if components else 'unknown',
                                            'reason': 'annual_total_mismatch' if total_conflict else None},
                        'source_review_status': 'rejected' if review and review['decision'] == 'rejected' else
                                                'no_cash_source' if not all_components and not zero_confirmed else
                                                'approved' if approved and not pending else
                                                'partially_reviewed' if any(c['review_status'] == 'approved' for c in all_components) else 'pending_review',
                        'changes': movement, 'annual_changes': annual_movement, 'basic_eps': eps, 'payout_basis': matched_basis,
                        'payout_percent': {**payout, 'calculation_scope': scope,
                        'label': 'Payout cả năm' if scope == 'confirmed_annual' else 'DPS các đợt / EPS',
                        'formula': 'dps_on_eps_basis / basic_eps * 100',
                        'definition': ('Tổng cổ tức tiền mặt cả năm đã xác nhận' if scope == 'confirmed_annual' else
                                       'Tổng cổ tức tiền mặt của các đợt đã công bố thuộc dữ liệu đang xem') +
                                      ' / EPS cùng năm và cơ sở cổ phiếu. Không dùng dòng tiền gộp hoặc ngày hạch toán thay thế.'},
                        'coverage_confirmed': complete, 'unresolved_notices': sorted(set(errors+unhandled+conflicts)),
                        'conflicting_notices': conflicts})
    all_profit_years = sorted({c['profit_year'] for n in cash for c in n['components']})
    # Mọi khoản tiền mặt hiệu lực, không giới hạn năm đang xem: lợi suất 12 tháng
    # cần cả đợt tạm ứng của năm lợi nhuận chưa có BCTC.
    cash_rows = sorted((c for year in all_profit_years for c in cash_components(cash, year)),
                       key=lambda c: (c.get('record_date') or '', c['notice_id'], c['profit_year']))
    across_years = payment_calendar(timeline, all_profit_years, mode, pending_amendments)
    payment_year_groups = [g for g in across_years['groups'] if g['payment_year'] in years]
    profit_calendar = payment_calendar(timeline, years, mode, pending_amendments)
    profit_rows = sorted((row for group in profit_calendar['groups'] for row in group['items']),
                         key=lambda row: (row['profit_year'], row.get('record_date') or '', row['notice_id']))
    return {'payment_year_groups': payment_year_groups, 'collection': {k: ledger[k] for k in ['id', 'sha256', 'review', 'review_revision']},
            'catalog': {k: payload[k] for k in ['catalog_complete', 'pages_visited', 'expected_pages', 'catalog_count', 'security_url', 'as_of', 'retrieved_at', 'start_year', 'end_year']},
            'source_capabilities': payload.get('source_capabilities'),
            **({'data_source_policy': payload['data_source_policy']} if payload.get('data_source_policy') else {}),
            'supplementary_disclosures': payload.get('supplementary_disclosures'),
            'market_event_supplement': payload.get('market_event_supplement'),
            'rights_index': payload.get('rights_index'),
            'automatic_metadata_amendments': book['metadata_amendments'], 'automatic_payment_amendments': book['payment_amendments'],
            'automatic_revision_amendments': book['revision_amendments'],
            'reference_basis_date': target,
            'reference_basis': anchor,
            'trend_summary': trend_summary(out),
            'source_references': [{'url': r['url'], 'sha256': r['sha256']} for r in payload.get('provenance', [])],
            'payment_timeline': profit_rows,
            'cash_components': [{k: c.get(k) for k in ('notice_id', 'profit_year', 'record_date', 'dps_vnd', 'review_status')}
                                for c in cash_rows],
            'payment_calendar': profit_calendar,
            'payment_timeline_state': ('confirmed_no_cash' if out and all(y.get('no_cash_policy') for y in out) else 'observations'),
            'share_distribution_events': shares['events'],
            'missing_share_distribution_extractions': shares['missing_extraction_notice_ids'],
            'timeline': sorted(timeline, key=lambda n: (n['published_date'] or '', n['notice_id']), reverse=True),
            'years': out, 'basis_events': basis, 'missing': [],
            'limitations': ['Tổng mức công bố theo năm chưa mô phỏng thu nhập trên một cổ phiếu nắm giữ xuyên kỳ. Độ đầy đủ năm và cơ sở điều chỉnh là hai điều kiện riêng.',
                            'Ngày đăng ký cuối cùng và lịch thanh toán không chứng minh ngày không hưởng quyền hoặc tiền thực nhận.',
                            'DPS tham chiếu quy về ngày tham chiếu hiển thị, độc lập với ngày thu nguồn; không mô phỏng tài khoản và phần lẻ.']}


def payment_timeline(notices, years, mode):
    """Cùng cổng hiệu lực/duyệt với phép phân tích; frontend không chọn lại quyền.

    Giữ khoản có mâu thuẫn trong lịch để đối chiếu, nhưng không tự cấp phép
    cộng tiền. Trạng thái số tổng và lỗi nguồn vẫn nằm ở kết quả từng năm.
    """
    active = [n for n in notices if n['kind'] in CASH_KINDS and n.get('effective_status') != 'canceled'
              and (n.get('review_status') != 'rejected' if mode == 'preview' else n.get('review_status') == 'approved')]
    rows = [c for year in years for c in cash_components(active, year)]
    return sorted(rows, key=lambda c: (c['profit_year'], c.get('record_date') or '', c['notice_id']))


def trend_summary(rows):
    """Mô tả các cặp năm liên tiếp đủ cơ sở, không vượt qua năm bị thiếu.

    Chuỗi dương là DPS công bố theo năm lợi nhuận trong khoảng đang xem;
    không khẳng định doanh nghiệp đã chuyển tiền cho nhà đầu tư.
    """
    transitions, observed_transitions, missing = [], [], []
    longest = streak = confirmed_longest = confirmed_streak = 0
    previous_year = None
    for row in rows:
        cell = row['reference_dps']
        if cell['value'] is None:
            missing.append({'year': row['year'], 'reason': cell['reason']})
        # Có khoản dương chứng minh năm có công bố tiền mặt, không cần quy
        # đổi DPS để đếm sự hiện diện. Không gọi chuỗi quan sát là đủ năm.
        known = row['known_dps']['value']
        positive = known is not None and Decimal(known) > 0
        streak = (streak + 1 if previous_year == row['year'] - 1 else 1) if positive else 0
        longest = max(longest, streak)
        confirmed_positive = positive and row['calculation_scope'] == 'confirmed_annual'
        confirmed_streak = (confirmed_streak + 1 if previous_year == row['year'] - 1 else 1) if confirmed_positive else 0
        confirmed_longest = max(confirmed_longest, confirmed_streak)
        previous_year = row['year']
        for field, target in [('changes', observed_transitions), ('annual_changes', transitions)]:
            delta = row[field]['delta']['value']
            if delta is not None:
                target.append({'from_year': row['year'] - 1, 'to_year': row['year'],
                               'direction': 'increase' if Decimal(delta) > 0 else 'decrease' if Decimal(delta) < 0 else 'unchanged'})
    return {'requested_years': len(rows), 'comparable_years': len(rows) - len(missing),
            'missing_years': missing, 'transitions': transitions,
            'observed_transitions': observed_transitions,
            'confirmed_annual_years': sum(r['calculation_scope'] == 'confirmed_annual' for r in rows),
            'annual_comparable_years': sum(r['calculation_scope'] == 'confirmed_annual'
                                           and r['reference_dps']['value'] is not None for r in rows),
            'longest_confirmed_positive_streak_in_selection': confirmed_longest,
            'longest_positive_streak_in_selection': longest}


def payment_calendar(notices, years, mode, pending_amendments):
    """Nhóm lịch nguồn theo năm trả, không cộng DPS khác cơ sở thành thu nhập.

    Phạm vi vẫn là các năm lợi nhuận đang chọn. Sửa chưa giải quyết không
    được biến lịch cũ thành một lịch thanh toán đã xác nhận.
    """
    groups = {}
    by_id = {n['notice_id']: n for n in notices}
    uncertain = set()
    for amendment in pending_amendments:
        targets = {n['notice_id'] for n in notices
                   if n.get('published_date') in amendment.get('reference_dates', [])}
        uncertain.update(targets or by_id.keys())
    for row in payment_timeline(notices, years, mode):
        unresolved = row['notice_id'] in uncertain
        scheduled = None if unresolved else row.get('scheduled_payment_date')
        year = int(scheduled[:4]) if scheduled else None
        original = by_id[row['notice_id']].get('original_scheduled_payment_date')
        groups.setdefault(year, []).append({
            **row, 'scheduled_payment_date': scheduled,
            'record_to_payment_days': elapsed_days(row.get('record_date'), scheduled),
            'schedule_shift_days': elapsed_days(original, scheduled),
            'schedule_reason': 'unresolved_amendment' if unresolved else 'missing_payment_schedule' if not scheduled else None})
    return {'scope': 'selected_profit_years', 'profit_years': list(years), 'confirmed_received': False,
            'groups': [{'payment_year': year, 'items': sorted(items, key=lambda r: (
                        r.get('scheduled_payment_date') or '', r['profit_year'], r['notice_id']))}
                       for year, items in sorted(groups.items(), key=lambda pair: (pair[0] is None, pair[0] or 0))]}


def elapsed_days(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days if start and end else None
