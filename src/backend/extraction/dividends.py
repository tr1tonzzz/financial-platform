"""Trích thông báo VSDC: tách khoản theo năm lợi nhuận, không coi lịch trả là thực nhận."""
from datetime import datetime
from decimal import Decimal, localcontext
import re
import hashlib
from pathlib import Path

from backend.collection.html import lines
from backend.extraction import share_distributions


# Hợp đồng của bộ trích, lưu kèm từng lần thu; không suy khả năng của bộ nguồn cũ
# từ phiên bản code đang chạy. Chỉ khai báo trường đã có logic trích thực tế.
SOURCE_CAPABILITIES = {
    'schema_version': 1,
    'fields': {'record_date': True, 'scheduled_payment_date': True,
               'ex_date': True, 'policy_document': False, 'annual_cash_total': True,
               'stock_dividend_ratio': True, 'stock_dividend_profit_year': True},
}


def parser_fingerprint():
    """Hash cả quy tắc tiền mặt và CP; sửa module con cũng tạo provenance mới."""
    digest = hashlib.sha256()
    for module_path in [Path(__file__), Path(share_distributions.__file__)]:
        digest.update(module_path.name.encode())
        digest.update(module_path.read_bytes())
    return digest.hexdigest()



def cash_blockers(notice):
    """Thiếu lịch trả là thiếu của dòng thời gian, không làm mất số DPS đã trích."""
    return set(notice.get('reasons', [])) - {'missing_confirmed_basis_effective_date', 'missing_payment_schedule',
                                            'unresolved_share_ratio', 'mixed_paid_and_free_share_rights'}


def annual_cash_totals(text, par_value=None):
    """Chỉ nhận tổng tiền mặt cả năm ghi rõ; 'còn lại' không chứng minh đủ năm."""
    output = []
    for line in text.splitlines():
        match = re.search(r'(?:tổng\s+(?:mức|tỷ lệ|cổ tức)|cổ tức\s+(?:tiền mặt|bằng tiền)\s+cả năm)'
                          r'[^\n]{0,60}?năm\s*(20\d{2})[^\n]{0,35}?(?:là|:|đạt)\s*'
                          r'([\d.,]+)\s*(%|đồng\s*/\s*(?:cổ phiếu|cp))', line, re.I)
        if not match or not re.search(r'tiền mặt|bằng tiền', line, re.I):
            continue
        scope = line[:match.end()]
        if (re.search(r'đợt|tạm ứng|còn lại|dự kiến|kế hoạch|tối đa', scope, re.I)
                or len(set(re.findall(r'năm\s*(20\d{2})', scope, re.I))) != 1):
            continue
        year, raw, unit = match.groups()
        if unit == '%':
            if not par_value or not re.search(r'mệnh giá', line, re.I):
                continue
            with localcontext() as context:
                context.prec = 64
                amount = Decimal(raw.replace(',', '.')) * Decimal(par_value) / 100
        else:
            if not re.fullmatch(r'\d+|\d{1,3}(?:\.\d{3})+', raw):
                continue
            amount = Decimal(raw.replace('.', ''))
        if amount == amount.to_integral_value() and 0 <= amount < 10**30:
            output.append({'profit_year': int(year), 'total_dps_vnd': str(int(amount)), 'source_text': line})
    return output


def rights_index_differences(index, notices):
    """So ngày quyền của hai nguồn, không ghi đè ô đang có hoặc dùng làm ngày công bố."""
    by_id = {n['notice_id']: n for n in notices}
    return [{'notice_id': item['notice_id'], 'index_record_date': item['record_date'],
             'notice_record_date': by_id[item['notice_id']]['record_date']}
            for item in index['records'] if item['notice_id'] in by_id
            and item['record_date'] != by_id[item['notice_id']]['record_date']]

def iso_date(raw):
    try:
        return datetime.strptime(raw, '%d/%m/%Y').date().isoformat()
    except (ValueError, TypeError):
        return None


def field_date(text, label):
    matches = re.findall(label+r'\s*:?\s*(?:(?:dự kiến|bắt đầu|từ|vào|ngày)\s+)*(\d{1,2}/\d{1,2}/\d{4})', text, re.I)
    dates = {iso_date(raw) for raw in matches}
    # Hai lịch khác nhau trong cùng ngữ cảnh không được lấy lịch đầu tiên.
    return next(iter(dates)) if len(dates) == 1 and None not in dates else None


def cash_sections(body, purpose, kind):
    """Dùng cùng phạm vi tiền mặt cho ngày trả và phép suy DPS từ tỷ lệ."""
    headings = list(re.finditer(r'(?im)^\s*\d+[.)]\s*(?:Tham dự|Tổ chức|Trả|Chi trả|Tạm ứng|Phát hành|Thực hiện|Lấy ý kiến)[^\n]*', body))
    sections = [body[h.end():headings[i+1].start() if i+1 < len(headings) else len(body)]
                for i, h in enumerate(headings) if re.search(r'cổ tức.*(?:bằng tiền|tiền mặt)', h.group(), re.I)]
    if not sections and kind == 'cash_dividend' and not re.search(r'đại hội|họp|ý kiến|quyền mua', purpose, re.I):
        sections = [body]
    return sections


def cash_payment_date(body, purpose, kind):
    """Đọc lịch trả trong đúng mục tiền mặt; ngày họp/nhận cổ phiếu không thay thế."""
    payment = field_date(body, r'(?:Ngày|Thời gian) (?:thanh toán|chi trả)')
    if payment or re.search(r'(?:Ngày|Thời gian) (?:thanh toán|chi trả)\s*:', body, re.I):
        return payment
    dates = {field_date(section, r'Thời gian thực hiện') for section in cash_sections(body, purpose, kind)}
    return next(iter(dates)) if len(dates) == 1 and None not in dates else None


def integer(raw):
    return int(raw.replace('.', '').replace(' ', ''))


def cash_rate_dps(body, purpose, kind, par):
    """Chỉ suy DPS khi nguồn ghi rõ % mệnh giá trong đúng mục tiền mặt.

    Không dùng % quyền biểu quyết/cổ phiếu, không mặc định mệnh giá 10.000,
    không chọn tỷ lệ đầu tiên khi thông báo có nhiều đợt hoặc nhiều tỷ lệ.
    """
    if par is None or par <= 0:
        return None
    candidates = []
    for scope in cash_sections(body, purpose, kind):
        for line in scope.splitlines():
            match = re.search(r'(?:Tỷ|Tỉ) lệ (?:thực hiện|chi trả|trả cổ tức|cổ tức)\s*:\s*(\d+(?:[.,]\d+)?)\s*%\s*(?:trên\s*)?mệnh giá\b', line, re.I)
            if match and len(re.findall(r'\d+(?:[.,]\d+)?\s*%', line)) == 1:
                candidates.append((match, line))
    if len(candidates) != 1:
        return None
    match, line = candidates[0]
    percent = Decimal(match[1].replace(',', '.'))
    with localcontext() as context:
        context.prec = 64
        value = percent * par / 100
    if value != value.to_integral_value() or value >= 10**30:
        return None
    return {'value': str(int(value)), 'value_origin': 'calculated',
            'formula': 'cash_percent * par_value_vnd / 100',
            'inputs': {'cash_percent': str(percent), 'par_value_vnd': str(par)},
            'source_text': line}


def share_change_details(body, kind):
    """Giữ quyền mua/ESOP và số cổ phiếu như đầu vào, không coi là cổ phiếu miễn phí.

    Tỷ lệ được mua khác hệ số thưởng. Số tăng thực đăng ký có phần lẻ làm
    tròn, không được chia hai tổng để thay tỷ lệ quyền hoặc cổ phiếu bình quân.
    """
    if kind not in {'share_registration', 'share_credit', 'rights_issue', 'free_share_issue', 'mixed'}:
        return None
    def quantity(label):
        match = re.search(label+r'\s*:?\s*([\d.]+)\s*(?:cổ phiếu|chứng khoán)', body, re.I)
        return str(integer(match.group(1))) if match else None
    additional = quantity(r'Số lượng (?:chứng khoán|cổ phiếu) (?:tăng|đăng ký bổ sung|bổ sung)')
    current = quantity(r'(?:Số lượng (?:chứng khoán|cổ phiếu) (?:hiện tại|sau khi thay đổi)|Tổng số lượng (?:chứng khoán|cổ phiếu))')
    ratio = re.search(r'(?:Tỷ|Tỉ) lệ (?:thực hiện|phát hành)[^\n]*?(\d+)\s*:\s*(\d+)', body, re.I)
    price = re.search(r'Giá (?:phát hành|chào bán|đặt mua)\s*:?\s*([\d.]+)\s*đồng', body, re.I)
    nature = ('employee_issue' if re.search(r'ESOP|người lao động|cán bộ.*công nhân viên', body, re.I) else
              'conversion' if re.search(r'chuyển đổi trái phiếu|hoán đổi cổ phiếu', body, re.I) else
              'subscription' if kind == 'rights_issue' or re.search(r'quyền mua|chào bán', body, re.I) else
              'free_share_issue' if kind in {'free_share_issue', 'mixed'} or re.search(r'trả cổ tức bằng cổ phiếu|từ nguồn vốn chủ sở hữu', body, re.I) else
              'unclassified')
    return {'nature': nature, 'additional_shares': additional, 'registered_shares_after': current,
            'subscription_ratio': {'old_shares': int(ratio[1]), 'offered_shares': int(ratio[2]), 'source_text': ratio[0]}
            if nature == 'subscription' and ratio and int(ratio[1]) > 0 else None,
            'issue_price_vnd': str(integer(price[1])) if price else None,
            'basis_reconciliation': 'free_ratio_and_confirmed_effective_date' if nature == 'free_share_issue' else
            'requires_eps_share_basis_and_issue_terms',
            'uses_registered_count_as_weighted_average': False}


def parse_notice(document, ticker):
    headings = document.all(cls='title-category')
    contents = document.all(cls='content-category')
    dates = document.all(cls='time-newstcph')
    if len(headings) != 1 or len(contents) != 1 or len(dates) != 1:
        raise ValueError('Cấu trúc thông báo VSDC không xác định duy nhất')
    title = ' '.join(headings[0].text().split())
    if not re.match(re.escape(ticker)+r'\s*:', title):
        raise ValueError('Mã trên tiêu đề VSDC không khớp')
    body = '\n'.join(lines(contents[0]))
    dated = re.search(r'(\d{1,2}/\d{1,2}/\d{4})', dates[0].text())
    published = iso_date(dated.group(1)) if dated else None
    fields = {}
    for row in contents[0].all(cls='row'):
        cells = row.all(cls='item-info')
        if len(cells) == 2:
            fields[' '.join(cells[0].text().split()).rstrip(':')] = ' '.join(cells[1].text().split())
    source_ticker = fields.get('Mã chứng khoán')
    if source_ticker and source_ticker != ticker:
        raise ValueError('Mã chứng khoán trong nội dung không khớp')
    return parse_notice_text(body, ticker, title, published, fields)


def parse_notice_text(body, ticker, title, published, fields):
    """Dùng chung quy tắc cho HTML gốc và văn bản hiệu lực sau đính chính.

    Văn bản hiệu lực do resolver ghép từ đoạn trước/sau có nguồn; nó không
    ghi đè HTML hay kết quả trích gốc. Đọc lại toàn bộ để kiểm tổng và tỷ lệ.
    """
    purpose_match = re.search(r'(?:^|\n)\s*[-+–]?\s*Lý do (?:và )?mục đích\s*:?\s*([^\n]+)', body, re.I)
    purpose = purpose_match.group(1).strip() if purpose_match else fields.get('Lý do mục đích') or title
    source_ticker = fields.get('Mã chứng khoán')
    credit = bool(re.search(r'ngày hạch toán', title, re.I))
    registration = bool(re.search(r'(?:điều chỉnh thông tin|đăng ký bổ sung).*số lượng (?:cổ phiếu|chứng khoán)|chứng nhận điều chỉnh|đăng ký bổ sung|Giấy chứng nhận đăng ký chứng khoán thay đổi', title, re.I))
    amendment = not registration and not credit and bool(re.search(r'điều chỉnh|thay đổi|đính chính|hủy|huỷ', title, re.I))
    cash = bool(re.search(r'cổ tức.*bằng tiền|cổ tức.*tiền mặt', purpose, re.I))
    stock = bool(re.search(r'cổ tức.*cổ phiếu|tăng vốn.*(?:chủ sở hữu|vốn chủ)|phát hành.*(?:chủ sở hữu|vốn chủ)|phát hành cổ phiếu.*(?:trả|chi trả) cổ tức', purpose, re.I))
    paid_rights = bool(re.search(r'quyền mua|ESOP|chuyển đổi trái phiếu|người lao động', purpose, re.I))
    kind = ('share_credit' if credit else 'share_registration' if registration else 'amendment' if amendment else 'mixed' if cash and stock else 'cash_dividend' if cash else
            'rights_issue' if paid_rights else 'free_share_issue' if stock else 'shareholder_meeting' if re.search(r'đại hội|họp|ý kiến', purpose, re.I) else 'rights_issue' if re.search(r'quyền mua|phát hành|chuyển đổi|ESOP', purpose, re.I) else 'unsupported_corporate_action')
    reasons = []
    if not published:
        reasons.append('missing_published_date')
    if not source_ticker and not amendment:
        reasons.append('missing_security_identity')
    par_values = {integer(raw) for raw in re.findall(r'Mệnh giá\s*:\s*(\d+|\d{1,3}(?:\.\d{3})+)\s*đồng', body, re.I)}
    par = next(iter(par_values)) if len(par_values) == 1 else None
    record = field_date(body, r'Ngày đăng ký cuối cùng')
    payment = cash_payment_date(body, purpose, kind) if kind in {'cash_dividend', 'mixed'} else None
    if kind in {'cash_dividend', 'mixed', 'free_share_issue'} and record is None:
        reasons.append('missing_record_date')
    components = []
    total = None
    total_calculation = None
    amount_pattern = r'(?:được nhận|nhận được|nhận|tương đương)\s+([\d.]+)\s*đồng'
    if cash:
        amounts = re.findall(amount_pattern, body, re.I)
        total_calculation = cash_rate_dps(body, purpose, kind, par)
        if amounts:
            total = integer(amounts[0])
        else:
            if total_calculation is not None:
                total = int(total_calculation['value'])
        if total_calculation and amounts:
            total_calculation['reported_value'] = str(total)
            total_calculation['reconciliation'] = 'matched' if total == int(total_calculation['value']) else 'different'
            if total_calculation['reconciliation'] == 'different':
                reasons.append('cash_ratio_amount_mismatch')
        if len(amounts) > 1:
            for line in body.splitlines():
                hits = re.findall(amount_pattern, line, re.I)
                years = set(int(y) for y in re.findall(r'(?:năm\s*|đợt\s*\d+\s*/)(20\d{2})', line, re.I))
                if len(hits) == 1 and len(years) == 1:
                    components.append({'profit_year': next(iter(years)), 'dps_vnd': str(integer(hits[0])),
                                       'final': bool(re.search(r'còn lại|đợt cuối', line, re.I)), 'source_text': line})
        elif total is not None:
            cash_purpose = ' '.join(part for part in re.split(r'\s+và\s+', purpose, flags=re.I) if re.search(r'cổ tức|tạm ứng', part, re.I))
            years = set(int(y) for y in re.findall(r'(?:năm\s*|đợt\s*\d+\s*/)(20\d{2})', cash_purpose, re.I))
            if len(years) == 1:
                components = [{'profit_year': next(iter(years)), 'dps_vnd': str(total),
                               'final': bool(re.search(r'còn lại|đợt cuối', purpose, re.I)), 'source_text': purpose}]
                if total_calculation and not amounts:
                    components[0]['calculation'] = total_calculation
        if total is not None and not components and par:
            # Một số thông báo chia năm bằng % mệnh giá thay vì lặp số đồng. Giữ đoạn nguồn và đối chiếu tổng.
            parts = re.findall(r'(?:cổ tức|tạm ứng)[^;()\n]*?năm\s*(20\d{2})\s*(?:là|:)\s*([\d.,]+)\s*%', body, re.I)
            for year, percent in parts:
                with localcontext() as context:
                    context.prec = 64
                    amount = Decimal(percent.replace(',', '.')) * par / 100
                if amount == amount.to_integral_value():
                    components.append({'profit_year': int(year), 'dps_vnd': str(int(amount)),
                                       'final': False, 'source_text': next(line for line in body.splitlines() if year in line and percent in line),
                                       'calculation': {'value': str(int(amount)), 'value_origin': 'calculated',
                                                       'formula': 'cash_percent * par_value_vnd / 100',
                                                       'inputs': {'cash_percent': percent.replace(',', '.'), 'par_value_vnd': str(par)}}})
        if total is None or not components or sum(int(c['dps_vnd']) for c in components) != total:
            reasons.append('unresolved_profit_year_components')
        # Đối chiếu hai cách biểu diễn ngay trên cùng dòng nguồn. Không lấy
        # tỷ lệ của đợt khác hoặc tỷ lệ cổ phiếu để kiểm số tiền mặt.
        if par:
            for line in body.splitlines():
                amounts = re.findall(amount_pattern, line, re.I)
                percents = re.findall(r'(?<![\d.,])([\d]+(?:[.,]\d+)?)\s*%', line)
                if len(amounts) == len(percents) == 1:
                    expected = Decimal(percents[0].replace(',', '.')) * par / 100
                    if expected != integer(amounts[0]) and 'cash_ratio_amount_mismatch' not in reasons:
                        reasons.append('cash_ratio_amount_mismatch')
                        break
        if payment is None:
            reasons.append('missing_payment_schedule')
    parsed_shares = share_distributions.parse_share_distributions(body, purpose, kind)
    ratio = None
    if stock and paid_rights:
        reasons.append('mixed_paid_and_free_share_rights')
    if stock and not paid_rights:
        items = parsed_shares['items']
        if len(items) == 1 and items[0]['ratio']:
            source_ratio = items[0]['ratio']
            ratio = {**{key: int(Decimal(source_ratio[key])) if Decimal(source_ratio[key]) == Decimal(source_ratio[key]).to_integral_value()
                        else source_ratio[key] for key in ['old_shares', 'additional_shares']},
                     'factor': source_ratio['factor'], 'raw': ' · '.join(source_ratio['source_texts'])}
        if ratio is None:
            reasons.append('unresolved_share_ratio')
    # Mốc đăng ký quyền không chứng minh cổ phiếu mới đã có quyền đợt tiền mặt sau.
    if stock or registration:
        reasons.append('missing_confirmed_basis_effective_date')
    if amendment:
        reasons.append('unresolved_amendment')
    ex_label = r'Ngày (?:giao dịch không hưởng quyền|không hưởng quyền|GDKHQ)'
    ex_date = field_date(body, ex_label)
    # Ô có nhãn nhưng lỗi/mâu thuẫn ngày khác với nguồn không công bố trường đó.
    # Giữ trạng thái riêng cho dữ kiện đối chiếu, không đổi nhãn thành ngày CafeF.
    ex_status = 'available' if ex_date else 'unresolved' if re.search(ex_label, body, re.I) else 'missing'
    return {'ticker': ticker, 'title': title, 'kind': kind, 'published_date': published,
            'record_date': record, 'scheduled_payment_date': payment, 'ex_date': ex_date, 'vsdc_ex_date_status': ex_status,
            'trading_date': field_date(body, r'Ngày giao dịch chính thức'),
            'credit_date': (field_date(body, r'Ngày hạch toán') or
                            field_date(body, r'hạch toán[^\n]*?vào ngày')) if credit else None,
            'registration_date': field_date(body, r'Đã đăng ký bổ sung chứng khoán tại VSD(?:C)? kể từ ngày'),
            'payment_status': 'scheduled' if payment else 'unknown', 'confirmed_paid_at': None,
            'par_value_vnd': str(par) if par is not None else None,
            'total_dps_vnd': str(total) if total is not None else None,
            'total_dps_calculation': total_calculation,
            'components': components, 'share_ratio': ratio, 'basis_effective_date': None,
            'share_distributions': parsed_shares,
            'annual_cash_totals': annual_cash_totals(body, par),
            'share_change': share_change_details(body, kind),
            'basis_status': 'unconfirmed', 'reference_dates': sorted(set(iso_date(d) for d in re.findall(r'ngày\s+(\d{1,2}/\d{1,2}/\d{4})', body, re.I) if iso_date(d))), 'amendment_status': 'unresolved' if amendment else 'original',
            'review_status': 'pending_review', 'parse_status': 'parsed' if not reasons else 'needs_resolution',
            'reasons': reasons, 'source_fields': fields, 'source_text': body}
