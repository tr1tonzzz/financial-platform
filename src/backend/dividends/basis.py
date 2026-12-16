"""Đối chiếu cơ sở cổ phiếu theo khoảng dùng trong từng phép tính.

Ngày thu nguồn không phải ngày tham chiếu DPS. Ngày hạch toán/giao dịch
không tự thay ngày GDKHQ hoặc cơ sở hồi tố của EPS.
"""
from datetime import date
from decimal import Decimal, InvalidOperation
import re

from backend.analytics import result
from .review import basis_evidence_candidates


def valid_date(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def free_share_factor(value):
    """Chỉ hệ số tăng cổ phiếu miễn phí hữu hạn, không nhận quyền mua hoặc 0."""
    try:
        return (Decimal(value) if isinstance(value, str) and len(value) <= 100
                and re.fullmatch(r'\d+(?:\.\d+)?', value) and Decimal(value) > 1 else None)
    except (InvalidOperation, ValueError):
        return None


def reference_date(payload, components, requested=None):
    latest = max((c['record_date'] for c in components if c.get('record_date')), default=None)
    selected = requested or (min(payload['as_of'], latest) if latest else min(payload['as_of'], f"{payload['end_year']}-12-31"))
    try:
        if date.fromisoformat(selected).isoformat() != selected or selected > payload['as_of']:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError('Ngày tham chiếu cổ phiếu phải hợp lệ và không vượt ngày chốt nguồn') from None
    return selected


def reference_basis(payload, components, requested=None):
    """Cơ sở mặc định là quyền tiền mặt cụ thể, không phải số CP cuối ngày.

    Một đợt luôn có cùng cơ sở với chính nó, kể cả đồng thời có quyền cổ
    phiếu. Ngày nhập riêng vẫn là cơ sở lịch và cần chuỗi điều chỉnh đủ nguồn.
    """
    when = reference_date(payload, components, requested)
    eligible = sorted({c['notice_id'] for c in components if c.get('record_date') == when}) if requested is None else []
    # Một quyền cụ thể làm mốc; trùng ĐKCC chưa chứng minh hai quyền độc lập
    # cùng cơ sở khi thiếu GDKHQ. Các quyền khác vẫn qua phép đối chiếu.
    anchors = eligible[-1:]
    anchored = [c for c in components if c.get('notice_id') in anchors]
    ex_dates = (sorted({c['ex_date'] for c in anchored})
                if anchored and all(valid_date(c.get('ex_date')) for c in anchored) else [])
    return {'kind': 'cash_entitlement' if anchors else 'calendar_date', 'date': when,
            'notice_ids': anchors, 'ex_dates': ex_dates}


def share_event_effect(notice):
    """Nhận diện thay đổi trạng thái giao dịch, không suy thời điểm phát hành.

    Ngày được giao dịch của cổ phiếu ESOP đã hạn chế chuyển nhượng không
    phải ngày tăng số cổ phiếu để tính EPS. Chỉ phân loại khi nội dung ghi
    rõ việc giải tỏa, hoặc đồng thời ghi chuyển tài khoản và điều kiện giao
    dịch của chứng khoán hạn chế. Thông báo phát hành/đăng ký vẫn cần kiểm.
    """
    change = notice.get('share_change') or {}
    if (notice.get('kind') != 'share_credit' or notice.get('record_date')
            or change.get('nature') != 'employee_issue' or notice.get('share_ratio')
            or change.get('additional_shares') or change.get('registered_shares_after')):
        return None
    text = re.sub(r'\s+', ' ', notice.get('effective_source_text', notice.get('source_text', ''))).strip()
    unlocked = re.search(r'(?:hết|kết thúc|giải tỏa)[^.]{0,40}hạn chế chuyển nhượng', text, re.I)
    transfer = re.search(r'từ tài khoản chứng khoán chờ giao dịch sang tài khoản chứng khoán giao dịch', text, re.I)
    restriction = re.search(
        r'chứng khoán hạn chế chuyển nhượng chỉ được phép giao dịch sau khi '
        r'[^.]{1,60}điều chỉnh loại chứng khoán hạn chế chuyển nhượng', text, re.I)
    matches = [unlocked] if unlocked else [transfer, restriction] if transfer and restriction else []
    if not matches:
        return None
    return {'kind': 'trading_status_change', 'method': 'explicit_restricted_share_trading',
            'evidence': [m.group() for m in matches]}


def event_reconciliation_requirements(events):
    """Liệt kê dữ kiện còn thiếu ngay cả khi chưa xác nhận độ phủ.

    Tick độ phủ không bổ sung ngày, tỷ lệ hay quan hệ phát hành. Giữ các
    yêu cầu này độc lập để người duyệt biết chứng từ nào cần đối chiếu.
    """
    requirements = []
    for event in events:
        reasons = []
        if event['kind'] in {'free_share_issue', 'mixed'}:
            if free_share_factor((event.get('share_ratio') or {}).get('factor')) is None:
                reasons.append('unresolved_share_ratio')
            proof = event.get('confirmed') or {}
            when = event.get('ex_date') or (proof.get('effective_date') if proof.get('date_kind') == 'ex_date' else None)
            if not valid_date(when):
                reasons.append('missing_confirmed_basis_effective_date')
        elif event['kind'] == 'share_credit':
            reasons.append('missing_original_share_event')
        else:
            reasons.append('eps_issuance_reconciliation')
        requirements.extend({'notice_id': event['notice_id'], 'reason': reason} for reason in reasons)
    return requirements


def relevant_events(events, start, end, ticker):
    """Giới hạn bằng mốc nguồn, không gán ngày hiệu lực cho sự kiện thiếu mốc."""
    links = basis_evidence_candidates(events, ticker, end)
    linked = {c['notice_id'] for cs in links.values() for c in cs}
    output = []
    for n in events:
        if n.get('ticker', ticker) != ticker or n.get('effective_status') == 'canceled':
            continue
        if n['notice_id'] in linked:
            continue  # Chứng từ của sự kiện gốc không thành một lần tăng cổ phiếu nữa.
        if n.get('published_date') and n['published_date'] > end:
            continue
        if valid_date(n.get('ex_date')) and not start <= n['ex_date'] <= end:
            continue
        completed = [c.get('credit_date') for c in links.get(n['notice_id'], []) if c.get('credit_date')]
        if completed and len(set(completed)) == 1 and completed[0] <= start:
            continue
        if n.get('registration_date') and n['registration_date'] <= start:
            continue
        if share_event_effect(n):
            continue
        output.append(n)
    return output


def share_chain(events, start, end, ticker):
    chain, unresolved = [], []
    links = basis_evidence_candidates(events, ticker, end)
    for n in relevant_events(events, start, end, ticker):
        proof = n.get('confirmed') or {}
        when = n.get('ex_date') or (proof.get('effective_date') if proof.get('date_kind') == 'ex_date' else None)
        factor = (n.get('share_ratio') or {}).get('factor')
        if n['kind'] not in {'free_share_issue', 'mixed'} or free_share_factor(factor) is None or not valid_date(when):
            unresolved.append(n['notice_id'])
            continue
        if start <= when <= end:
            completed = [(c.get('credit_date'), c['notice_id']) for c in links.get(n['notice_id'], [])
                         if valid_date(c.get('credit_date')) and c['status'] not in {'after_cutoff', 'inconsistent_dates'}]
            chain.append({'notice_id': n['notice_id'], 'effective_date': when, 'date_kind': 'ex_date',
                          'record_date': n.get('record_date'), 'completion_evidence': completed,
                          'factor': factor, 'source': n.get('source'),
                          'review_status': n.get('review_status')})
    reason = 'unresolved_share_basis_event' if unresolved else None
    if len({e['effective_date'] for e in chain}) != len(chain):
        reason = 'ambiguous_share_event_chain'
    return sorted(chain, key=lambda e: e['effective_date']), reason, unresolved


def normalize_dps(components, events, payload, resolution, target, reason=None, mode='approved', anchor=None):
    if reason:
        return result(reason=reason), [], []
    dates = [c['record_date'] for c in components if c.get('record_date')]
    if len(dates) != len(components):
        return result(reason='missing_record_date'), [], []
    if (anchor and anchor['kind'] == 'cash_entitlement' and components
            and all(c['notice_id'] in anchor['notice_ids'] and c['record_date'] == target for c in components)):
        total = sum((Decimal(c['dps_vnd']) for c in components), Decimal(0))
        return result(total, status='preview' if mode == 'preview' else 'available',
                      basis_method='same_entitlement_basis', anchor_notice_ids=anchor['notice_ids']), [], []
    start, end = min([target, *dates]), max([target, *dates])
    same_record = [n['ex_date'] for n in events if valid_date(n.get('ex_date')) and n.get('record_date') in dates]
    if same_record: start = min(start, *same_record)
    if start < f"{payload['start_year']-1}-01-01" or end > payload['as_of']:
        return result(reason='incomplete_share_basis_coverage'), [], []
    chain, blocked, unresolved = share_chain(events, start, end, payload['ticker'])
    if blocked:
        return result(reason=blocked, notice_ids=unresolved, basis_interval={'start': start, 'end': end}), [], unresolved
    if not resolution.get('basis_complete'):
        return result(reason='share_basis_not_confirmed', basis_interval={'start': start, 'end': end}), [], []
    if mode == 'approved' and any(e.get('review_status') != 'approved' for e in chain):
        return result(reason='not_approved'), [], []
    total, used = Decimal(0), []
    for c in components:
        factor, identifiers = Decimal(1), []
        for event in chain:
            # Hai chiều quy đổi đều dùng cùng sự kiện đã xác định; không
            # áp hệ số vào EPS hoặc mô phỏng số cổ phiếu tài khoản thực tế.
            if c.get('ex_date') and valid_date(c['ex_date']):
                before = c['ex_date'] <= event['effective_date']
            elif event.get('record_date') and c['record_date'] <= event['record_date']:
                # Cùng đợt chốt quyền tiền mặt/cổ phiếu: tiền mặt thuộc cổ
                # phiếu cũ, dù ĐKCC nằm sau ngày GDKHQ của cổ phiếu thưởng.
                before = True
            elif any(completed <= c['record_date'] for completed, _ in event['completion_evidence']):
                before = False
            else:
                return result(reason='missing_cash_share_basis', notice_ids=[c['notice_id'], event['notice_id']]), [], [event['notice_id']]
            if anchor and anchor['kind'] == 'cash_entitlement':
                # Cơ sở đích cũng là quyền tiền mặt: cùng ngày chốt với
                # thưởng/cổ tức cổ phiếu vẫn dùng cổ phiếu cũ của đợt quyền.
                if len(anchor.get('ex_dates', [])) == 1:
                    after_target = anchor['ex_dates'][0] > event['effective_date']
                elif event.get('record_date') and target <= event['record_date']:
                    after_target = False
                elif any(completed <= target for completed, _ in event['completion_evidence']):
                    after_target = True
                else:
                    return result(reason='missing_reference_share_basis', notice_ids=[event['notice_id']],
                                  basis_interval={'start': start, 'end': end}), [], [event['notice_id']]
            else:
                after_target = target >= event['effective_date']
            if before == after_target:
                factor *= Decimal(event['factor']) if before else 1 / Decimal(event['factor'])
                identifiers.append(event['notice_id'])
        total += Decimal(c['dps_vnd']) / factor
        used.append({'notice_id': c['notice_id'], 'raw_dps_vnd': c['dps_vnd'], 'factor': str(factor), 'chain': identifiers})
    return result(total, status='preview' if mode == 'preview' else 'available',
                  basis_method='verified_event_chain', basis_interval={'start': start, 'end': end}), used, []


def payout_basis(ledger, year, eps, components, basis, zero_policy=None, mode='approved'):
    """Nhánh không biến động chỉ kiểm khoảng EPS và các ngày quyền liên quan."""
    payload = ledger['payload']
    review = ledger.get('review') or {}
    resolution = review.get('resolution', {}) if review.get('decision') == 'approved' else {}
    evidence = eps.get('evidence') or {}
    proof = dict(collection_id=ledger['id'], collection_sha256=ledger['sha256'],
                 review_revision=ledger['review_revision'], eps_run_id=eps.get('run_id'),
                 eps_source_sha256=evidence.get('source_sha256'))
    blockers = []
    checks = [('comparative_check', 'conflicting_eps_versions'), ('reconciliation', 'conflicting_calculated_eps')]
    for key, reason in checks:
        if (eps.get(key) or {}).get('status') == 'different':
            blockers.append('eps_restatement_requires_basis' if key == 'comparative_check' and
                            (eps.get('version_context') or {}).get('status') == 'restatement_disclosed' else reason)
    if eps.get('input_version_conflicts'):
        blockers.append('eps_restatement_requires_basis' if (eps.get('version_context') or {}).get('status') == 'restatement_disclosed'
                        else 'conflicting_eps_inputs_versions')
    if eps.get('input_value_conflicts'): blockers.append('conflicting_eps_input_values')
    published = evidence.get('report_published_date')
    if eps.get('source_kind') in {'ssc_table', 'pdf_statement'}:
        if not published: blockers.append('missing_eps_publication_date')
        elif published > payload['as_of']: blockers.append('eps_source_after_cutoff')
    def blocked(reason):
        return dict(status='unavailable', reason=reason, blockers=list(dict.fromkeys([reason, *blockers])), **proof)
    dates = [c['record_date'] for c in components if c.get('record_date')]
    start, end = min([f'{year}-01-01', *dates]), max([f'{year}-12-31', *dates, *([published] if published else [])])
    affected = relevant_events(basis, start, end, payload['ticker']) if not zero_policy else []
    proof.update(period_start=start, through_date=end)
    if affected:
        proof['events_requiring_reconciliation'] = [n['notice_id'] for n in affected]
        proof['reconciliation_requirements'] = event_reconciliation_requirements(affected)
    if not resolution.get('basis_complete') and not zero_policy:
        return blocked('share_basis_not_confirmed')
    if (not payload['catalog_complete'] or payload['pages_visited'] != payload['expected_pages']
            or not payload['start_year'] <= year <= payload['end_year'] or payload['as_of'] < f'{year}-12-31'):
        return blocked('incomplete_share_basis_coverage')
    if (eps.get('source_kind') not in {'ssc_table', 'pdf_statement'} or evidence.get('ticker') != payload['ticker']
            or evidence.get('scope') != 'consolidated' or evidence.get('fiscal_year') != year):
        return blocked('missing_confirmed_eps_basis')
    if zero_policy and eps.get('value') is not None and Decimal(eps['value']) > 0:
        material = [r for r in blockers if r != 'eps_restatement_requires_basis']
        if material:
            return blocked(material[0])
        # Tử số 0 được chứng từ xác nhận vẫn là 0 trên mọi cơ sở cổ phiếu.
        # Giữ riêng EPS gốc/trình bày lại; không cần gán hệ số để tính 0/EPS
        # dương. Sai số trích, xung đột không giải thích và nguồn tương lai
        # vẫn bị chặn, không được bỏ qua chỉ vì tử số bằng 0.
        return dict(status='verified', reason=None, method='reviewed_no_cash_policy',
                    no_cash_policy=zero_policy, zero_is_basis_invariant=True,
                    preserved_eps_basis_context=list(dict.fromkeys(blockers)),
                    **proof)
    if affected:
        # Chỉ nhánh cổ phiếu miễn phí có chính sách hồi tố được ghi rõ trong
        # thuyết minh. Quyền mua/ESOP, chứng nhận mồ côi hoặc thiếu GDKHQ vẫn
        # cần đối chiếu; không áp cùng một hệ số vào mọi loại phát hành.
        from backend.extraction.parser import norm
        policies = (eps.get('share_basis') or {}).get('note_policies', [])
        source_year = eps.get('source_fiscal_year')
        policies = [p for p in policies if p.get('fiscal_year') == source_year
                    and p.get('method') == 'annual_bonus_restatement'
                    and (mode == 'preview' or p.get('review_status') == 'approved')
                    and all(s in norm(' '.join(e['text'] for e in p.get('entries', [])))
                            for s in ['dieuchinh', 'cophieuthuong', 'trongnam'])]
        eligible = all(n['kind'] in {'free_share_issue', 'mixed'} and n.get('ex_date')
                       and n.get('share_ratio') and (mode == 'preview' or n.get('review_status') == 'approved') for n in affected)
        included = [n['ex_date'] for n in affected if n.get('ex_date') and source_year
                    and f'{source_year}-01-01' <= n['ex_date'] <= f'{source_year}-12-31']
        if eps.get('source_kind') == 'pdf_statement' and policies and eligible and included and not blockers:
            numerator, chain, _ = normalize_dps(components, basis, payload, resolution, max(included), mode=mode)
            if numerator['value'] is not None:
                return dict(status='verified', reason=None, method='source_eps_note_and_bonus_chain',
                            numerator_dps=numerator['value'], dps_basis_chain=chain,
                            eps_basis_date=max(included), note_policies=policies, **proof)
        return blocked('unresolved_share_basis_event' if any(n['kind'] == 'unsupported_corporate_action' for n in affected)
                       else 'eps_basis_requires_event_reconciliation')
    if blockers: return blocked(blockers[0])
    if not zero_policy and (not components or len(dates) != len(components)):
        return blocked('missing_record_date')
    if any(not f'{payload["start_year"]-1}-01-01' <= d <= payload['as_of'] for d in dates):
        return blocked('incomplete_share_basis_coverage')
    return dict(status='verified', reason=None, method='reviewed_no_cash_policy' if zero_policy else 'reviewed_stable_share_basis',
                no_cash_policy=zero_policy, **proof)
