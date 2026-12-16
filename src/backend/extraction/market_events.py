"""Đọc lịch sử quyền CafeF; ngày sự kiện không tự xác định năm lợi nhuận."""
from datetime import datetime
from decimal import Decimal
import hashlib
import json
import re

from backend.collection.html import Document, lines


def parse_history(raw, ticker):
    root = Document(raw).root
    symbols = root.all(identifier='symbolbox')
    if len(symbols) != 1 or symbols[0].text().strip().upper() != ticker:
        raise ValueError('Trang CafeF không khớp mã doanh nghiệp')
    blocks = [n for n in root.all('div', cls='tt') if any(
        a.text().strip() == 'Lịch sử trả cổ tức chia thưởng và tăng vốn »' for a in n.all('a'))]
    if len(blocks) != 1:
        raise ValueError('Không xác định duy nhất lịch sử quyền CafeF')
    tips = blocks[0].all('div', cls='tooltip')
    if len(tips) != 1:
        raise ValueError('Cấu trúc lịch sử quyền CafeF thay đổi')
    middle, bottom = tips[0].all('div', cls='middle'), tips[0].all('div', cls='bottom')
    if (len(middle) != 1 or len(bottom) != 1
            or 'Ngày hiển thị là ngày GD không hưởng quyền' not in bottom[0].text()
            or 'Ngày hiển thị là ngày phát hành' not in bottom[0].text()):
        raise ValueError('CafeF chưa xác định rõ loại ngày của lịch sử quyền')
    # Dòng màu có chú giải ngày phát hành. Không gán loại ngày GDKHQ cho
    # ESOP/phát hành chỉ vì chúng nằm trong cùng tooltip với cổ tức.
    issuance = {' '.join(n.text().split()) for n in middle[0].all('font')}
    events, current = [], None
    for line in lines(middle[0]):
        match = re.match(r'^-?\s*(\d{1,2}/\d{1,2}/\d{4})\s*:\s*(.+)$', line)
        if match:
            current = datetime.strptime(match[1], '%d/%m/%Y').date().isoformat()
            body = match[2]
        elif current and re.match(r'^(?:Cổ tức|Thưởng|Quyền mua|Phát hành)', line, re.I):
            body = line
        else:
            raise ValueError('Dòng lịch sử CafeF chưa được nhận diện; không bỏ qua để báo đầy đủ')
        is_issuance = any(' '.join(line.lstrip('- ').split()) in value for value in issuance)
        kind = ('cash_dividend' if re.match(r'Cổ tức bằng Tiền\b', body, re.I) else
                'free_share_issue' if re.match(r'(?:Cổ tức|Thưởng) bằng Cổ phiếu\b', body, re.I) else
                'unsupported_corporate_action')
        rate = re.search(r'tỷ lệ\s*([\d.,]+)\s*%', body, re.I)
        percent = None
        if rate:
            if not re.fullmatch(r'\d+(?:[.,]\d{1,6})?', rate[1]):
                raise ValueError('Tỷ lệ quyền CafeF không rõ định dạng')
            percent = format(Decimal(rate[1].replace(',', '.')), 'f')
        if kind != 'unsupported_corporate_action' and percent is None:
            raise ValueError('Quyền cổ tức CafeF thiếu tỷ lệ')
        fact = {'ticker': ticker, 'date': current, 'date_kind': 'issue_date' if is_issuance else 'ex_date',
                'kind': kind, 'percent': percent, 'source_text': body,
                'profit_year': None, 'scheduled_payment_date': None, 'confirmed_paid_at': None}
        fact['event_id'] = hashlib.sha256(json.dumps(fact, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        # Hai dòng giống nhau có thể là hai khoản, không tự xóa trùng. Chúng
        # không được tự ghép với một thông báo VSDC khi chưa phân biệt được.
        events.append(fact)
    return events


def matches_notice(event, notice, cutoff):
    """Đối chiếu tỷ lệ và khoảng ngày công bố–đăng ký, không tính lùi ngày quyền."""
    if event['ticker'] != notice.get('ticker') or event['date_kind'] != 'ex_date':
        return False
    published, record = notice.get('published_date'), notice.get('record_date')
    if not published or not record or not published <= event['date'] < record <= cutoff:
        return False
    if event['kind'] == 'cash_dividend' and notice['kind'] in {'cash_dividend', 'mixed'}:
        par = notice.get('par_value_vnd')
        amount = notice.get('total_dps_vnd')
        return bool(par and amount and Decimal(event['percent']) * Decimal(par) == Decimal(amount) * 100)
    if event['kind'] == 'free_share_issue' and notice['kind'] in {'free_share_issue', 'mixed'}:
        factor = (notice.get('share_ratio') or {}).get('factor')
        return bool(factor and Decimal(factor) == 1 + Decimal(event['percent']) / 100)
    return False


def prepare_market_dates(payload):
    """Tách ngày VSDC để đối chiếu; trường sử dụng ex_date được giao cố định cho CafeF."""
    if (payload.get('data_source_policy') or {}).get('mode') != 'fixed_field_sources':
        return
    for notice in payload['notices']:
        if 'vsdc_ex_date' not in notice:
            notice['vsdc_ex_date'] = (notice.get('ex_date')
                if (notice.get('ex_date_source') or {}).get('provider') != 'cafef' else None)
        notice['ex_date'] = None
        notice.pop('ex_date_source', None)


def apply_market_dates(payload):
    """Ghép ngày CafeF với đợt VSDC hai chiều duy nhất, giữ độc lập chứng từ gốc."""
    supplement = payload.get('market_event_supplement') or {}
    if supplement.get('status') != 'collected':
        return
    fixed = (payload.get('data_source_policy') or {}).get('mode') == 'fixed_field_sources'
    if fixed:
        prepare_market_dates(payload)
    else:
        # Bản lịch sử giữ ngữ nghĩa nguồn cũ khi trích lại, không đổi nhãn ngầm.
        for notice in payload['notices']:
            if (notice.get('ex_date_source') or {}).get('provider') == 'cafef':
                notice['ex_date'] = None
                notice.pop('ex_date_source')
    events = supplement['events']
    # Quan hệ sửa/hủy chưa được duyệt không dùng để đoán một đợt đích.
    # Mọi ứng viên cùng khớp vẫn khiến phép ghép bị chặn.
    matches = {n['notice_id']: [i for i, event in enumerate(events) if matches_notice(event, n, payload['as_of'])]
               for n in payload['notices']}
    linked, unresolved, conflicts = [], [], []
    for notice in payload['notices']:
        candidates = matches[notice['notice_id']]
        if not candidates:
            if notice['notice_id'] in supplement.get('requested_notice_ids', []):
                unresolved.append(notice['notice_id'])
            continue
        dates = {events[i]['date'] for i in candidates}
        # Quyền tiền/cổ phiếu cùng ngày có thể ghép cùng một notice mixed,
        # nhưng mỗi dòng CafeF không được ghép sang nhiều notice VSDC.
        kinds = [events[i]['kind'] for i in candidates]
        unique = (len(dates) == 1 and len(kinds) == len(set(kinds))
                  and all(sum(i in group for group in matches.values()) == 1 for i in candidates))
        if not unique:
            unresolved.append(notice['notice_id'])
            continue
        observed = next(iter(dates))
        official_date = notice.get('vsdc_ex_date') if fixed else notice.get('ex_date')
        if official_date and official_date != observed:
            conflicts.append({'notice_id': notice['notice_id'], 'official_date': official_date, 'cafef_date': observed})
            continue
        if not notice.get('ex_date'):
            notice['ex_date'] = observed
            notice['ex_date_source'] = {**supplement['source'], 'provider': 'cafef',
                'event_ids': [events[i]['event_id'] for i in candidates],
                'observed_date': observed,
                'matching_method': 'unique_kind_ratio_and_publication_record_interval',
                'source_texts': [events[i]['source_text'] for i in candidates]}
            linked.append(notice['notice_id'])
    supplement['linked_notice_ids'] = linked
    supplement['unresolved_notice_ids'] = unresolved
    supplement['conflicts'] = conflicts


def has_market_date_source(notice, references):
    proof = notice.get('ex_date_source') or {}
    return (proof.get('provider') == 'cafef' and bool(proof.get('event_ids'))
            and notice.get('ex_date') == proof.get('observed_date')
            and (proof.get('url'), proof.get('sha256')) in references)
