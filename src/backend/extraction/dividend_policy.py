"""Trích điều khoản tổng năm ghi rõ; không cộng các đợt để tạo bằng chứng.

Chỉ nhận số tiền trên mỗi cổ phiếu và năm ngay trong câu tổng năm. Kế
hoạch, tạm ứng, khoản còn lại hoặc tỷ lệ trên lợi nhuận không là tổng DPS.
"""
import hashlib
import json
import re
from decimal import Decimal, localcontext
from backend.extraction.parser import norm


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def policy_document_candidate(document):
    title = document.get('title', '')
    return bool(re.search(r'nghị quyết|báo cáo thường niên|annual report|resolution',
                          document.get('report_type', '')+' '+title, re.I) and
                not re.search(r'tờ trình|dự kiến|trình\s+(?:đại hội|đhđcđ)|proposal|draft', title, re.I))


def annual_policy_facts(text):
    """Ghép dòng do PDF ngắt chữ, giữ nguyên trích đoạn để người duyệt đọc.

    Không suy năm từ tiêu đề/ngày đăng. Mẫu hẹp chủ động bỏ qua bảng hoặc
    câu chưa rõ nghĩa thay vì gán năm cho số tiền gần nhất trên trang.
    """
    value = re.sub(r'\s+', ' ', text).strip()
    starts = r'(?:Tổng\s+(?:mức\s+)?cổ tức|The\s+total\s+(?:cash\s+)?dividend)'
    amount = r'(?<![\d.,])(\d{1,3}(?:[.,]\d{3})+|\d+)(?![\d.,])\s*(?:đồng\s*/\s*(?:cổ phiếu|cổ phần|cp)|VND\s*/\s*share)'
    output = []
    for match in re.finditer(starts, value, re.I):
        # Một câu tổng không được đọc tràn qua khoản tiếp theo hoặc mục khác.
        tail = value[match.start():match.start()+300]
        paid = re.search(amount, tail, re.I)
        if not paid:
            continue
        excerpt = tail[:paid.end()]
        if re.search(r'[.!?]\s+(?=[A-Za-zÀ-ỹĐđ])', excerpt):
            continue
        years = re.findall(r'(?:năm(?:\s+tài chính)?|(?:fiscal\s+)?year|in)\s+(20\d{2})', excerpt, re.I)
        if len(set(years)) != 1:
            continue
        # Nhãn có thể sai dấu khi OCR ("bảng tiền"/"bằng tiền"). Dùng
        # chuẩn hóa nhãn như bộ đọc BCTC; không sửa chữ số, năm hoặc excerpt.
        cash_label = any(label in norm(excerpt) for label in ['bangtien', 'tienmat']) or re.search(r'\bcash\b', excerpt, re.I)
        if (not cash_label
                or re.search(r'còn lại|tạm ứng|đợt|kế hoạch|dự kiến|tối thiểu|tối đa|remaining|interim|plan|propos|at least|at most', excerpt, re.I)):
            continue
        # Tiêu đề kế hoạch ngay trước câu cũng không biến thành kết quả năm.
        context = value[max(0, match.start()-100):match.start()]
        if re.search(r'(?:kế hoạch|dự kiến|proposed|plan for)[^.?!]{0,85}$', context, re.I):
            continue
        raw = paid.group(1)
        if '.' in raw and ',' in raw:
            continue
        total = str(int(raw.replace('.', '').replace(',', '')))
        if len(total) > 29:
            continue
        output.append({'decision': 'cash_dividend_total', 'profit_year': int(years[0]),
                       'total_dps_vnd': total, 'excerpt': excerpt})
    # Chỉ xác nhận không tiền mặt khi câu nguồn nói rõ điều đó, không suy từ
    # việc nghị quyết chỉ nhắc cổ phiếu hoặc không thấy thông báo tiền mặt.
    zero = r'(?:không\s+(?:thực hiện\s+)?(?:chi trả|chia|trả)\s+cổ tức\s+(?:bằng tiền|tiền mặt)\s+(?:cho\s+)?(?:năm tài chính|năm)\s+(20\d{2}))'
    for match in re.finditer(zero, value, re.I):
        prefix = value[max(0, match.start()-80):match.start()]
        if not re.search(r'dự kiến|đề xuất|đề nghị|tờ trình', prefix, re.I):
            output.append({'decision': 'no_cash_dividend', 'profit_year': int(match[1]),
                           'total_dps_vnd': '0', 'excerpt': match.group()})
    # Một quyết định ghi TOÀN BỘ cổ tức năm bằng cổ phiếu là bằng chứng
    # đóng về hình thức phân phối. Chỉ nhắc một đợt cổ phiếu thì chưa đủ.
    stock_only = r'Thông qua\s+(?:phương án\s+)?(?:chi trả|chia|trả)\s+cổ tức\s+(?:của\s+|cho\s+)?(?:năm tài chính|năm)\s+(20\d{2})'
    for match in re.finditer(stock_only, value, re.I):
        if re.search(r'dự kiến|kế hoạch|đề xuất|đề nghị|tờ trình', value[max(0, match.start()-80):match.start()], re.I):
            continue
        tail = value[match.end():match.end()+220]
        entire = re.search(r'Hình thức\s+(?:chi trả|trả)\s*:\s*Toàn bộ\s+bằng cổ phiếu', tail, re.I)
        if entire and not re.search(r'năm\s+20\d{2}|dự kiến|kế hoạch|tạm ứng|đợt|tiền mặt|bằng tiền', tail[:entire.end()], re.I):
            output.append({'decision': 'no_cash_dividend', 'profit_year': int(match[1]),
                           'total_dps_vnd': '0', 'excerpt': value[match.start():match.end()+entire.end()],
                           'zero_cash_reason': 'entire_annual_dividend_in_shares'})
    # Quyết định có thể trình bày phương án cả năm bằng tỷ lệ trên vốn
    # điều lệ thay vì ghi sẵn DPS. Chỉ tính khi cùng mục có mệnh giá và tỷ
    # lệ tiền mặt rõ ràng; không dùng % lợi nhuận hoặc mệnh giá mặc định.
    cash_section = r'Phương án\s+(?:chi trả|chia|trả)\s+cổ tức\s+(?:năm tài chính|năm)\s+(20\d{2})\s+bằng tiền(?:\s+mặt)?'
    for match in re.finditer(cash_section, value, re.I):
        if re.search(r'dự kiến|kế hoạch|đề xuất|đề nghị|tờ trình', value[max(0, match.start()-80):match.start()], re.I):
            continue
        tail = value[match.end():match.end()+1400]
        boundary = re.search(r'\b\d+\.\d+\.\s|Phương án\s+(?:chi trả|chia|trả)', tail, re.I)
        tail = tail[:boundary.start()] if boundary else tail
        if any(int(y) != int(match[1]) for y in re.findall(r'năm(?:\s+tài chính)?\s+(20\d{2})', tail, re.I)):
            continue
        pars = re.findall(r'Mệnh giá\s*:?\s*(\d{1,3}(?:[.,]\d{3})+|\d+)\s*(?:VND|đồng)\s*/\s*(?:cổ phần|cổ phiếu)', tail, re.I)
        rates = list(re.finditer(r'([\d]+(?:[.,]\d+)?)\s*%\s*/\s*(?:Vốn điều lệ|mệnh giá)', tail, re.I))
        labels = list(re.finditer(r'Tỷ lệ\s+chi trả\s+cổ tức', tail, re.I))
        if len(pars) != 1 or len(rates) != 1 or re.search(r'còn lại|tạm ứng|đợt|dự kiến|kế hoạch', value[match.start():match.end()], re.I):
            continue
        # OCR hai cột có thể đọc ô tỷ lệ trước nhãn. Chỉ nhận khi cặp
        # nhãn/ô duy nhất nằm cạnh nhau trong cùng mục tiền mặt cả năm.
        if len(labels) != 1 or abs(labels[0].start()-rates[0].start()) > 80:
            continue
        par = Decimal(pars[0].replace('.', '').replace(',', ''))
        percent = Decimal(rates[0][1].replace(',', '.'))
        with localcontext() as context:
            context.prec = 64
            total = par*percent/100
        if par <= 0 or total != total.to_integral_value() or total >= 10**29:
            continue
        output.append({'decision': 'cash_dividend_total', 'profit_year': int(match[1]),
                       'total_dps_vnd': str(int(total)), 'excerpt': value[match.start():match.end()]+tail,
                       'calculation': {'formula': 'cash_percent * par_value_vnd / 100',
                                       'inputs': {'cash_percent': str(percent), 'par_value_vnd': str(int(par))}}})
    return output


def document_policy_candidates(payload, field='annual_cash_policies'):
    """Trả bằng chứng đúng doanh nghiệp, chứng từ và thời điểm của bộ nguồn."""
    references = {(r['url'], r['sha256']) for r in payload.get('provenance', [])}
    documents = {d['document_id']: d for d in (payload.get('supplementary_disclosures') or {}).get('documents', [])}
    candidates = []
    for fact in (payload.get('disclosure_evidence') or {}).get(field, []):
        document = documents.get(fact.get('document_id'))
        if (not document or not policy_document_candidate(document) or document.get('ticker') != payload['ticker']
                or not document.get('published_date') or document['published_date'] > payload['as_of']
                or not payload['start_year'] <= fact.get('profit_year', 0) <= payload['end_year']):
            continue
        sources = [a for a in document.get('attachments', [])
                   if a['sha256'] == fact.get('attachment_sha256') and (a['url'], a['sha256']) in references]
        if len(sources) != 1 or fact.get('evidence_id') != fingerprint({k: v for k, v in fact.items() if k != 'evidence_id'}):
            continue
        candidates.append({**fact, 'source': sources[0], 'document_title': document.get('title'),
                           **({'published_date': document['published_date']} if field == 'cash_plans' else {})})
    return candidates


def cash_plan_candidates(payload):
    """Fixed targets whose date and PDF page can be reviewed in this collection."""
    return [fact for fact in document_policy_candidates(payload, 'cash_plans')
            if fact.get('decision') == 'cash_dividend_plan' and fact.get('planned_dps') is not None
            and fact.get('excerpt') and type(fact.get('page')) is int and fact['page'] > 0
            and fact.get('publication_date_status') != 'unknown']


def cash_plan_facts(text):
    """Read a fixed cash target, with an explicit par value for percent-based targets."""
    prefix = (r'\bkế hoạch\s+(?:chi trả\s+|chia\s+)?cổ tức\s+(?:bằng tiền(?: mặt)?|tiền mặt)\s+'
              r'(?:cho\s+)?năm(?: tài chính)?\s+(20\d{2})\s*(?:là|:|ở mức)?\s*')
    integer = r'(\d{1,3}(?:\.\d{3})+|\d+)'
    unit = r'đồng\s*/\s*(?:cổ phiếu|cổ phần|cp)\b'
    clause = (rf'(?:{integer}\s*{unit}|'
              rf'(\d{{1,3}}(?:[,.]\d{{1,4}})?)\s*%\s*(?:trên\s+)?mệnh giá\s*'
              rf'\(\s*{integer}\s*{unit}\s*\))')
    output = []
    normalized = ' '.join(text.split())
    for match in re.finditer(prefix + clause, normalized, re.I):
        if re.match(r'\s*(?:đến|tới|[-–])\s*\d', normalized[match.end():], re.I):
            continue
        amount, rate, par = match[2], match[3], match[4]
        fact = {'decision': 'cash_dividend_plan', 'profit_year': int(match[1]), 'excerpt': match[0]}
        if amount:
            dps = Decimal(amount.replace('.', ''))
        else:
            percent = Decimal(rate.replace(',', '.'))
            par_value = Decimal(par.replace('.', ''))
            if not 0 <= percent <= 100 or par_value <= 0:
                continue
            with localcontext() as context:
                context.prec = 64
                dps = percent * par_value / 100
            fact.update(cash_percent=str(percent), par_value_vnd=str(par_value),
                        formula='cash_percent * par_value_vnd / 100')
        if len(dps.as_tuple().digits) <= 29:
            output.append({**fact, 'planned_dps': format(dps, 'f')})
    profit_floor = (r'\b(?:mức\s+)?cổ tức\s+(?:bằng tiền(?: mặt)?|tiền mặt)\s+'
                    r'năm(?: tài chính)?\s+(20\d{2})\s+tối thiểu\s+(?:bằng\s+)?'
                    r'(\d{1,3}(?:[,.]\d{1,4})?)\s*%\s+'
                    r'(kế hoạch\s+)?lợi nhuận sau thuế hợp nhất\b')
    for match in re.finditer(profit_floor, normalized, re.I):
        percent = Decimal(match[2].replace(',', '.'))
        if 0 <= percent <= 100:
            output.append({'decision': 'cash_dividend_plan', 'profit_year': int(match[1]),
                           'planned_dps': None, 'minimum_percent': str(percent),
                           'basis': 'planned_consolidated_profit' if match[3] else 'consolidated_profit',
                           'excerpt': match[0]})
    return output
