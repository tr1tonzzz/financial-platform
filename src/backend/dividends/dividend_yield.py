"""Lợi suất cổ tức tiền mặt theo giá cổ phiếu do người dùng nhập.

Hệ thống không thu giá thị trường. Giá là đầu vào của người dùng tại một ngày
và được trả lại cùng kết quả để biết lợi suất tính trên giá nào. Chỉ dùng các
khoản tiền mặt đã qua cùng cổng duyệt với phần lịch sử cổ tức.

Giá ở ngày tính là giá của cổ phiếu sau mọi đợt thưởng/cổ tức cổ phiếu đã chốt
quyền trước đó. DPS của đợt tiền mặt chốt quyền trước một đợt thưởng thuộc cổ
phiếu cũ, nên phải chia cho hệ số của đợt thưởng để cùng cơ sở với giá.
"""
from datetime import date, timedelta
from decimal import Decimal, localcontext

# Thưởng cổ phiếu và cổ tức cổ phiếu có hệ số từ thông báo VSDC.
FACTOR_KINDS = frozenset({'free_share_issue', 'mixed'})
# Sự kiện làm đổi số cổ phiếu nhưng chưa có cách quy đổi (phát hành có thu tiền...).
# Ghi nhận đăng ký/hạch toán chỉ là thủ tục của cùng một đợt, không tạo cơ sở mới.
BLOCKING_KINDS = frozenset({'rights_issue', 'unsupported_corporate_action'})
TRAILING_DAYS = 365


def plain(value):
    """Số thập phân dạng thường ('2000', không '2.00E+3') để frontend đọc như mọi ô khác."""
    return format(value.normalize(), 'f')


def percent(dps, price):
    with localcontext() as context:
        context.prec = 34
        return plain(Decimal(dps) * 100 / price)


def share_adjustment(history, start, end, mode, *, include_start):
    """Hệ số cổ phiếu tích lũy từ `start` tới `end` theo ngày ĐKCC của sự kiện.

    Trả (hệ số, các sự kiện đã dùng, các sự kiện chặn). `include_start` dùng khi
    `start` là ngày chốt quyền tiền mặt: đợt thưởng cùng ngày chốt vẫn tính vì
    tiền mặt của đợt đó trả trên cổ phiếu cũ.
    """
    factor, used, blocked = Decimal(1), [], []
    for event in history.get('basis_events', []):
        when = event.get('record_date')
        if event.get('kind') not in FACTOR_KINDS | BLOCKING_KINDS or not when:
            continue
        if not (start <= when <= end if include_start else start < when <= end):
            continue
        ratio = (event.get('share_ratio') or {}).get('factor')
        reviewed = mode == 'preview' or event.get('review_status') == 'approved'
        if event['kind'] in BLOCKING_KINDS or not ratio or Decimal(ratio) <= 0 or not reviewed:
            blocked.append(event['notice_id'])
            continue
        factor *= Decimal(ratio)
        used.append(event['notice_id'])
    return factor, sorted(used), sorted(blocked)


def profit_year_yields(history, price, as_of, mode):
    """DPS mỗi năm lợi nhuận (đã quy về cơ sở tham chiếu) đưa tiếp về cơ sở ngày giá."""
    anchor = history.get('reference_basis') or {}
    basis_date = history.get('reference_basis_date')
    factor, used, blocked = (share_adjustment(history, basis_date, as_of, mode,
                                              include_start=anchor.get('kind') == 'cash_entitlement')
                             if basis_date and basis_date <= as_of else (Decimal(1), [], []))
    rows = []
    for row in history.get('years', []):
        reference = row.get('reference_dps') or {}
        value, reason = reference.get('value'), reference.get('reason')
        # Tiền mặt bằng 0 đã xác nhận vẫn bằng 0 trên mọi cơ sở cổ phiếu.
        if value is not None and Decimal(value) != 0:
            if blocked:
                value, reason = None, 'unresolved_share_basis_event'
            elif basis_date and basis_date > as_of:
                value, reason = None, 'price_date_before_reference_basis'
            else:
                with localcontext() as context:
                    context.prec = 34
                    value = plain(Decimal(value) / factor)
        elif value is None:
            reason = reason or 'unavailable_dps'
        rows.append({'year': row['year'], 'source_dps_vnd': reference.get('value'), 'dps_vnd': value,
                     'calculation_scope': reference.get('calculation_scope'),
                     'value_percent': percent(value, price) if value is not None else None,
                     'status': 'available' if value is not None else 'unavailable',
                     'reason': None if value is not None else reason,
                     'basis_event_ids': used, 'blocking_event_ids': blocked})
    return rows


def trailing_yield(history, price, as_of, mode):
    """Cộng tiền mặt có ngày ĐKCC trong 12 tháng tới ngày giá, quy về cơ sở ngày giá.

    Ngày ĐKCC quyết định ai nhận tiền, nên dùng nó thay cho ngày thanh toán.
    """
    end = date.fromisoformat(as_of)
    start = end - timedelta(days=TRAILING_DAYS)
    window = {'start': start.isoformat(), 'end': as_of, 'date_field': 'record_date'}

    def inside(value):
        return bool(value) and start < date.fromisoformat(value) <= end

    components = [c for c in history.get('cash_components', []) if inside(c.get('record_date'))]
    used = [c for c in components if mode == 'preview' or c.get('review_status') == 'approved']
    pending = sorted({c['notice_id'] for c in components if c not in used})
    total, adjusted, blocked = Decimal(0), set(), set()
    with localcontext() as context:
        context.prec = 34
        for c in used:
            factor, events, stops = share_adjustment(history, c['record_date'], as_of, mode, include_start=True)
            total += Decimal(c['dps_vnd']) / factor
            adjusted.update(events)
            blocked.update(stops)
    collected_to = (history.get('catalog') or {}).get('as_of')
    warnings = []
    if pending:
        warnings.append('unapproved_cash_notices_in_window')
    if collected_to and collected_to < as_of:
        warnings.append('collection_older_than_price_date')
    base = {'window': window, 'notice_ids': sorted({c['notice_id'] for c in used}),
            'excluded_notice_ids': pending, 'basis_event_ids': sorted(adjusted),
            'blocking_event_ids': sorted(blocked), 'collection_as_of': collected_to, 'warnings': warnings}
    if blocked:
        return {**base, 'status': 'unavailable', 'reason': 'unresolved_share_basis_event',
                'dps_vnd': None, 'value_percent': None}
    return {**base, 'status': 'partial' if warnings else 'available', 'reason': None,
            'dps_vnd': plain(total), 'value_percent': percent(total, price)}


def dividend_yield(history, price_vnd, as_of, mode):
    """Trả bảng lợi suất; khi chưa có giá chỉ báo cần nhập giá, không đoán giá.

    Ngày giá là ngày cơ sở tham chiếu nếu người dùng đặt, nếu không là hôm nay.
    Chỉ lấy ngày hôm nay khi có giá: kết quả không giá phải giữ nguyên snapshot qua các ngày.
    """
    if price_vnd is None:
        return {'status': 'needs_price', 'price_vnd': None, 'price_date': as_of,
                'price_source': 'user_input', 'years': [], 'trailing_12m': None}
    as_of = as_of or date.today().isoformat()
    price = Decimal(price_vnd)
    if price <= 0:
        raise ValueError('Giá cổ phiếu phải lớn hơn 0')
    return {'status': 'available', 'price_vnd': plain(price), 'price_date': as_of, 'price_source': 'user_input',
            'reference_basis_date': history.get('reference_basis_date'),
            'years': profit_year_yields(history, price, as_of, mode),
            'trailing_12m': trailing_yield(history, price, as_of, mode),
            'formula': 'dps_vnd / share_factor_after_record_date / price_vnd * 100',
            'limitations': ['Giá do người dùng nhập; hệ thống không kiểm giá với sàn giao dịch.',
                            'Lợi suất là cổ tức tiền mặt trước thuế trên giá nhập, không gồm cổ tức cổ phiếu.',
                            'DPS của đợt chốt quyền trước đợt thưởng cổ phiếu được chia cho hệ số thưởng để cùng cơ sở với giá.',
                            'Lợi suất của năm đã qua không dự báo cổ tức năm tới.']}
