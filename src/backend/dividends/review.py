"""Gợi ý đối chiếu từ nội dung nguồn, không tạo quyết định duyệt hoặc sửa ledger."""
from datetime import date
import re
from copy import deepcopy

from backend.extraction.dividends import iso_date, field_date, parse_notice_text, cash_blockers, annual_cash_totals
from backend.extraction.dividend_policy import policy_document_candidate, document_policy_candidates, cash_plan_candidates


def no_cash_policy(payload, resolution, year):
    """Chứng từ được người duyệt đối chiếu thủ công, không suy từ sự vắng mặt.

    PDF chính sách là tham chiếu cho quyết định của người duyệt. Hàm không đọc
    nội dung PDF hoặc tự xác nhận nghị quyết nói gì.
    """
    policy = resolution.get('annual_cash_policies', {}).get(str(year))
    if (not isinstance(policy, dict) or set(policy) != {'decision', 'document_id', 'attachment_sha256'}
            or policy['decision'] != 'no_cash_dividend' or year not in resolution.get('complete_years', [])):
        return None
    documents = (payload.get('supplementary_disclosures') or {}).get('documents', [])
    matches = [d for d in documents if d['document_id'] == policy['document_id'] and d.get('ticker') == payload['ticker']]
    if len(matches) != 1:
        return None
    document = matches[0]
    if not policy_document_candidate(document):
        return None
    references = {(r['url'], r['sha256']) for r in payload.get('provenance', [])}
    sources = [r for r in document.get('attachments', []) if r['sha256'] == policy['attachment_sha256']
               and (r['url'], r['sha256']) in references]
    if len(sources) != 1 or not document.get('published_date') or document['published_date'] > payload['as_of']:
        return None
    return {**policy, 'profit_year': year, 'source': sources[0], 'document_title': document.get('title'),
            'verification_method': 'manual_source_review'}


def annual_total_candidates(payload, notices=None):
    """Bằng chứng tổng năm nằm trong nội dung đã thu; không suy từ tổng các đợt."""
    candidates = []
    for n in notices if notices is not None else payload['notices']:
        if n.get('effective_status') == 'canceled':
            continue
        for fact in annual_cash_totals(n.get('effective_source_text', n.get('source_text', '')), n.get('par_value_vnd')):
            if payload['start_year'] <= fact['profit_year'] <= payload['end_year']:
                candidates.append({**fact, 'notice_id': n['notice_id'], 'source': n['source']})
    return candidates


def annual_policy_suggestions(payload, *, notices=None, document_candidates=None):
    """Gợi ý chứng từ duy nhất về số/năm, không là quyết định duyệt.

    Chứng từ chính sách được thu cố định từ SSC; tổng năm ghi trong tin
    VSDC giữ là dữ kiện đối chiếu. Mâu thuẫn giữa hai loại bằng chứng chặn
    gợi ý; không chuyển nguồn tự động hoặc tự cấp quyết định duyệt.
    """
    documents = document_policy_candidates(payload) if document_candidates is None else document_candidates
    candidates = [{**c, 'decision': 'cash_dividend_total'} for c in annual_total_candidates(payload, notices)]
    candidates.extend(documents)
    suggestions = {}
    for year in range(payload['start_year'], payload['end_year'] + 1):
        choices = [c for c in candidates if c['profit_year'] == year]
        if not choices or len({(c['decision'], c['total_dps_vnd']) for c in choices}) != 1:
            continue
        extracted = [c for c in choices if c.get('evidence_id')]
        if not extracted:
            continue
        chosen = min(extracted, key=lambda c: (c.get('method') != 'pdf_text', c.get('page', 0), c['evidence_id']))
        suggestions[str(year)] = {'decision': chosen['decision'], 'evidence_id': chosen['evidence_id']}
    return suggestions


def annual_confirmation(payload, resolution, year, notices=None):
    """Xác nhận tổng năm có nguồn, độc lập với cơ sở điều chỉnh cổ phiếu.

    PDF chính sách được đối chiếu thủ công tại trang/đoạn ghi nhận; số gõ
    bởi người duyệt không trở thành số trích tự động hay ghi vào nguồn.
    """
    policy = resolution.get('annual_cash_policies', {}).get(str(year))
    if not policy:
        return None
    if set(policy) == {'decision', 'evidence_id'}:
        matches = [c for c in document_policy_candidates(payload) if c['evidence_id'] == policy['evidence_id']
                   and c['profit_year'] == year and c['decision'] == policy['decision']]
        if len(matches) == 1:
            return {**matches[0], 'source_text': matches[0]['excerpt'],
                    'verification_method': 'reviewed_extracted_document_policy'}
        return None
    if policy.get('decision') == 'no_cash_dividend':
        context = {**resolution, 'complete_years': [year]} if resolution.get('workflow_version') == 2 else resolution
        return no_cash_policy(payload, context, year)
    if policy.get('decision') != 'cash_dividend_total':
        return None
    value = policy.get('total_dps_vnd')
    if not isinstance(value, str) or not re.fullmatch(r'\d{1,29}', value):
        return None
    if set(policy) == {'decision', 'notice_id', 'total_dps_vnd'}:
        matches = [c for c in annual_total_candidates(payload, notices)
                   if c['profit_year'] == year and c['notice_id'] == policy['notice_id'] and c['total_dps_vnd'] == value]
        if len(matches) == 1:
            return {**policy, 'source': matches[0]['source'], 'source_text': matches[0]['source_text'],
                    'verification_method': 'reviewed_explicit_annual_total'}
        return None
    if set(policy) != {'decision', 'document_id', 'attachment_sha256', 'total_dps_vnd', 'page', 'excerpt'}:
        return None
    if (type(policy['page']) is not int or policy['page'] < 1 or not isinstance(policy['excerpt'], str)
            or str(year) not in policy['excerpt'] or not re.search(r'cổ tức', policy['excerpt'], re.I)):
        return None
    documents = (payload.get('supplementary_disclosures') or {}).get('documents', [])
    refs = {(r['url'], r['sha256']) for r in payload.get('provenance', [])}
    matches = [d for d in documents if d.get('document_id') == policy['document_id']
               and d.get('ticker') == payload['ticker'] and policy_document_candidate(d)
               and d.get('published_date') and d['published_date'] <= payload['as_of']]
    if len(matches) != 1:
        return None
    sources = [a for a in matches[0].get('attachments', []) if a['sha256'] == policy['attachment_sha256']
               and (a['url'], a['sha256']) in refs]
    if len(sources) != 1:
        return None
    return {**policy, 'source': sources[0], 'document_title': matches[0].get('title'),
            'verification_method': 'manual_source_review'}


def basis_evidence_candidates(notices, ticker, as_of):
    """Liệt kê chứng từ cùng ngày quyền, chưa kết luận ngày hiệu lực cơ sở.

    Chỉ dùng ngày ĐKCC ghi rõ trong thông báo hạch toán. Không ghép bằng
    ngày công bố gần nhất hoặc chia tổng cổ phiếu để đoán tỷ lệ phát hành.
    Nhiều ứng viên được giữ nguyên cho người duyệt đối chiếu.
    """
    active = [n for n in notices if n.get('ticker', ticker) == ticker and n.get('effective_status') != 'canceled']
    output = {}
    for original in active:
        if original['kind'] not in {'free_share_issue', 'mixed'} or not original.get('record_date'):
            continue
        linked = []
        for candidate in active:
            if candidate['kind'] != 'share_credit' or candidate.get('record_date') != original['record_date']:
                continue
            dates = [candidate[k] for k in ['credit_date', 'trading_date'] if candidate.get(k)]
            state = ('missing_date' if not dates else 'inconsistent_dates' if min(dates) < original['record_date'] else
                     'after_cutoff' if max(dates) > as_of else 'requires_review')
            linked.append({k: candidate.get(k) for k in ['notice_id', 'title', 'record_date', 'credit_date', 'trading_date', 'source']}
                          | {'status': state})
        if linked:
            output[original['notice_id']] = linked
    return output


def normalized_text(value):
    """Chuẩn hóa khoảng trắng/bullet, giữ ánh xạ tới vị trí trong chứng từ.

    Không bỏ dấu câu, chữ số hoặc sửa cách viết nghiệp vụ để ép khớp bản gốc.
    Bản trước phải xuất hiện duy nhất, liên tục trong nội dung đang hiệu lực.
    """
    chars, positions = [], []
    for match in re.finditer(r'\S+', value):
        token = match.group()
        if token in {'-', '+', '–'} and not value[value.rfind('\n', 0, match.start())+1:match.start()].strip():
            continue
        if chars:
            chars.append(' ')
            positions.append(match.start())
        chars.extend(token)
        positions.extend(range(match.start(), match.end()))
    return ''.join(chars), positions


def replace_source_section(body, before, after):
    text, offsets = normalized_text(body)
    expected, _ = normalized_text(before)
    if not expected or text.count(expected) != 1:
        return replace_source_fields(body, before, after)
    start = text.index(expected)
    end = start + len(expected)
    if (start and not text[start-1].isspace()) or (end < len(text) and not text[end].isspace()):
        return None
    return body[:offsets[start]] + after + body[offsets[end-1]+1:]


def replace_source_fields(body, before, after):
    """Bản đính chính có thể liệt kê nhiều trường không liền nhau ở bản gốc.

    Chỉ tách các nhãn quyền đã biết; từng giá trị trước phải khớp duy nhất
    với trường cùng nghĩa. Không xóa các dòng xen giữa hoặc bỏ phần dư.
    """
    label = r'Lý do (?:và )?mục đích|(?:Tỷ|Tỉ) lệ thực hiện|Ngày đăng ký cuối cùng|Ngày (?:thanh toán|chi trả)'
    pattern = r'(?im)^\s*[-+–]?\s*('+label+r')\s*:\s*'
    def sections(value):
        matches = list(re.finditer(pattern, value))
        if not matches or value[:matches[0].start()].strip():
            return []
        return [(m.group(1).lower().replace('và ', '').replace('tỉ', 'tỷ'),
                 value[m.end():matches[i+1].start() if i+1 < len(matches) else len(value)].strip())
                for i, m in enumerate(matches)]
    old, new = sections(before), sections(after)
    if not old or [k for k, _ in old] != [k for k, _ in new] or len({k for k, _ in old}) != len(old):
        return None
    replacements = []
    for (key, previous), (_, updated) in zip(old, new):
        matches = [m for m in re.finditer(pattern, body)
                   if m.group(1).lower().replace('và ', '').replace('tỉ', 'tỷ') == key]
        if len(matches) != 1:
            return None
        match = matches[0]
        end = body.find('\n', match.end())
        end = len(body) if end < 0 else end
        if normalized_text(body[match.end():end])[0] != normalized_text(previous)[0]:
            return None
        replacements.append((match.start(), end, match.group(1)+': '+updated))
    for start, end, value in sorted(replacements, reverse=True):
        body = body[:start]+value+body[end:]
    return body


def amendment_details(notice):
    text = notice.get('source_text', '')
    # Chỉ ngày gắn với số thông báo là tham chiếu bản gốc; ngày chi trả hoặc
    # ngày công văn trong cùng bài không được dùng để tự ghép sự kiện.
    dates = sorted({iso_date(raw) for raw in re.findall(
        r'(?:Thông báo|Công văn)\s+số\s+[^\n:;,]{1,100}?\s+ngày\s+(\d{1,2}/\d{1,2}/\d{4})', text, re.I)
        if iso_date(raw)})
    sections = re.search(
        r'Thông tin đã (?:thông báo|công bố)[^\n]*?:\s*(.*?)\s*[-–]?\s*Thông tin (?:điều chỉnh|đính chính)\s*:\s*(.*?)'
        r'(?=\n\s*(?:Lý do\s*:|Các nội dung khác)|$)', text, re.I | re.S)
    before, after = sections.groups() if sections else ('', '')

    def normalize(value):
        value = re.sub(r'chứng minh nhân dân|căn cước công dân\s*/\s*căn cước',
                       '<giấy tờ định danh>', value, flags=re.I)
        return ' '.join(value.split()).strip(' -–')

    # Chỉ gợi ý loại sửa giấy tờ đã kiểm chứng. Không suy "metadata" từ câu
    # "các nội dung khác không thay đổi": câu đó cũng có trong bản sửa tiền/ngày.
    metadata_only = bool(before and after and normalize(before) == normalize(after)
                         and before.strip() != after.strip()
                         and re.search(r'Các nội dung khác[^\n]*không thay đổi', text, re.I))
    # Nhận diện thay lịch trả chỉ khi hai đoạn nguồn khác đúng ngày thanh
    # toán; mọi chữ/số còn lại phải giống nhau. Không suy từ tiêu đề chung.
    payment_label = r'(?:Ngày|Thời gian) (?:thanh toán|chi trả)'
    payment_before, payment_after = field_date(before, payment_label), field_date(after, payment_label)
    def normalize_payment(value):
        return ' '.join(re.sub(r'((?:Ngày|Thời gian) (?:thanh toán|chi trả)\s*:?\s*)(?:Ngày\s+)?\d{1,2}/\d{1,2}/\d{4}',
                              r'\1<ngày thanh toán>', value, flags=re.I).split()).strip(' -–')
    payment_only = bool(payment_before and payment_after and payment_before != payment_after
                        and len(re.findall(payment_label, before, re.I)) == 1
                        and len(re.findall(payment_label, after, re.I)) == 1
                        and normalize_payment(before) == normalize_payment(after)
                        and re.search(r'Các nội dung khác[^\n]*không thay đổi', text, re.I))
    return {'reference_dates': dates, 'before': before.strip(), 'after': after.strip(),
            'payment_before': payment_before, 'payment_after': payment_after,
            'suggested_action': 'metadata_only' if metadata_only else 'payment_schedule' if payment_only else None}


def review_suggestions(payload):
    suggestions = {}
    by_id = {n['notice_id']: n for n in payload['notices']}
    for notice in payload['notices']:
        if notice['kind'] != 'amendment':
            continue
        details = amendment_details(notice)
        candidates = [n['notice_id'] for n in payload['notices']
                      if n['notice_id'] != notice['notice_id']
                      and n.get('published_date') in details['reference_dates']
                      and n.get('published_date') and notice.get('published_date')
                      and n['published_date'] <= notice['published_date']
                      and n.get('ticker', payload['ticker']) == payload['ticker']]
        matched = [i for i in candidates if details['before'] and details['after'] and
                   replace_source_section(by_id[i].get('source_text', ''), details['before'], details['after']) is not None]
        referenced = candidates[0] if len(candidates) == 1 else matched[0] if len(matched) == 1 else None
        suggestions[notice['notice_id']] = {
            **details, 'candidate_ids': candidates,
            'matched_candidate_ids': matched,
            'target_id': None,
            'referenced_notice_id': referenced,
        }
    def original(identifier, visited):
        if identifier in visited:
            return None
        referenced = suggestions[identifier]['referenced_notice_id']
        if referenced is None:
            return None
        if by_id[referenced]['kind'] != 'amendment':
            return referenced
        # Ngày không có giờ không đủ đặt thứ tự hai bản điều chỉnh cùng ngày.
        if by_id[referenced]['published_date'] >= by_id[identifier]['published_date']:
            return None
        return original(referenced, visited | {identifier})
    for identifier in suggestions:
        suggestions[identifier]['target_id'] = original(identifier, set())
    return suggestions


def reviewed_amendments(payload, resolution):
    """Hủy một revision chỉ vô hiệu revision đó, không hủy cả đợt gốc.

    Xét quyết định từ mới về cũ để việc hủy thông báo hủy khôi phục đúng
    nhánh trước đó. Validator buộc quan hệ tới amendment phải khác ngày,
    có tham chiếu nguồn và đi lùi thời gian, nên không tạo vòng phụ thuộc.
    """
    by_id = {n['notice_id']: n for n in payload['notices']}
    actions = resolution.get('amendments', {})
    canceled, resolved = set(), set()
    for identifier in sorted(actions, key=lambda i: (by_id[i].get('published_date') or '', i), reverse=True):
        if identifier in canceled:
            continue
        action = actions[identifier]
        resolved.add(identifier)
        if action['action'] == 'cancel':
            canceled.add(action['target_id'])
    return resolved, canceled


def financial_revisions(payload, resolved=(), canceled=()):
    """Dựng revision bằng thay đoạn nguồn chính xác, không cộng đợt tiền mới.

    Hỗ trợ sửa tiền/năm quyền/ngày quyền/tỷ lệ khi ghép được bản gốc duy
    nhất và trích lại đủ. Chuỗi cùng ngày, đoạn trước không khớp hoặc bản
    sửa chứa nội dung ngoài đoạn đã đối chiếu vẫn để nguyên blocker.
    """
    suggestions = review_suggestions(payload)
    originals = {n['notice_id']: n for n in payload['notices']}
    effective, revisions, broken = {}, {}, set()
    candidates = [(originals[i], s) for i, s in suggestions.items()
                  if i not in resolved and i not in canceled and s['target_id'] not in canceled
                  and s['target_id'] and s['suggested_action'] != 'metadata_only' and s['before'] and s['after']]
    counts = {}
    for notice, s in candidates:
        key = (s['target_id'], notice['published_date'])
        counts[key] = counts.get(key, 0) + 1
    for amendment, detail in sorted(candidates, key=lambda item: item[0]['published_date']):
        target = detail['target_id']
        current = effective.get(target, originals[target])
        if (target in broken or counts[(target, amendment['published_date'])] != 1
                or (detail['referenced_notice_id'] != target and detail['referenced_notice_id'] not in revisions
                    and detail['referenced_notice_id'] not in resolved)
                or current['kind'] not in {'cash_dividend', 'mixed', 'free_share_issue', 'unsupported_corporate_action'}
                or re.search(r'hủy|huỷ|dừng|không\s+(?:chi trả|trả|thực hiện)', detail['after'], re.I)
                or not re.search(r'Các nội dung khác[^\n]*không thay đổi', amendment.get('source_text', ''), re.I)):
            broken.add(target)
            continue
        body = replace_source_section(current.get('effective_source_text', current.get('source_text', '')),
                                      detail['before'], detail['after'])
        if body is None:
            broken.add(target)
            continue
        parsed = parse_notice_text(body, payload['ticker'], current['title'],
                                   current['published_date'], current.get('source_fields', {}))
        if (parsed['kind'] not in {'cash_dividend', 'mixed', 'free_share_issue'} or cash_blockers(parsed)
                or not parsed.get('record_date')
                or (parsed.get('scheduled_payment_date') and parsed['scheduled_payment_date'] < parsed['record_date'])):
            broken.add(target)
            continue
        if (payload.get('data_source_policy') or {}).get('mode') == 'fixed_field_sources':
            # Đính chính VSDC chỉ sửa ngày quan sát đối chiếu, không trở thành
            # nguồn thay thế cho ngày GDKHQ được giao cố định cho CafeF.
            parsed['vsdc_ex_date'] = parsed['ex_date']
            parsed['ex_date'] = None
        fields = ['kind', 'record_date', 'scheduled_payment_date', 'ex_date', 'ex_date_source',
                  'vsdc_ex_date', 'vsdc_ex_date_status', 'components', 'total_dps_vnd', 'share_ratio', 'share_distributions']
        changes = {field: {'before': deepcopy(current.get(field)), 'after': deepcopy(parsed.get(field))}
                   for field in fields if current.get(field) != parsed.get(field)}
        if not changes:
            broken.add(target)
            continue
        # Mọi số hiệu lực giữ cả nguồn gốc và từng chứng từ sửa. source_text
        # vẫn là văn bản gốc, không được gắn hash gốc cho văn bản đã ghép.
        entry = {**current, **{k: v for k, v in parsed.items() if k != 'source_text'},
                 'effective_source_text': body, 'original_values': current.get('original_values') or
                 {field: deepcopy(originals[target].get(field)) for field in fields},
                 'revision_notice_ids': [*current.get('revision_notice_ids', []), amendment['notice_id']],
                 'revision_sources': [*current.get('revision_sources', []), amendment.get('source')]}
        effective[target] = entry
        revisions[amendment['notice_id']] = {**detail, 'changes': changes, 'source': amendment.get('source')}
    return revisions, effective


def payment_updates(payload, resolved=(), canceled=()):
    """Áp chuỗi lịch trả có nguồn theo thứ tự, giữ nguyên bản thông báo gốc.

    Bản sửa phải trỏ duy nhất tới bản gốc, khớp lịch đang có và không sửa
    số tiền/quyền. Hai bản cùng ngày không có thứ tự đáng tin thì để tra soát.
    """
    suggestions = review_suggestions(payload)
    by_id = {n['notice_id']: n for n in payload['notices']}
    candidates = [(by_id[i], s) for i, s in suggestions.items()
                  if i not in resolved and i not in canceled and s['target_id'] not in canceled
                  and s['suggested_action'] == 'payment_schedule' and s['target_id']]
    counts = {}
    for notice, s in candidates:
        key = (s['target_id'], notice['published_date'])
        counts[key] = counts.get(key, 0) + 1
    updates, schedules, broken = {}, {}, set()
    for notice, suggestion in sorted(candidates, key=lambda pair: pair[0]['published_date']):
        target = suggestion['target_id']
        original = by_id[target]
        current = schedules.get(target, original.get('scheduled_payment_date'))
        if (target in broken or counts[(target, notice['published_date'])] != 1
                or (suggestion['referenced_notice_id'] != target and suggestion['referenced_notice_id'] not in updates
                    and suggestion['referenced_notice_id'] not in resolved)
                or original['kind'] not in {'cash_dividend', 'mixed'}
                or current != suggestion['payment_before']
                or (original.get('record_date') and suggestion['payment_after'] < original['record_date'])):
            broken.add(target)
            continue
        schedules[target] = suggestion['payment_after']
        updates[notice['notice_id']] = suggestion
    return updates, schedules


def validate_resolution(payload, resolution):
    """Mọi mốc/quan hệ do người duyệt xác nhận phải tham chiếu tài liệu đã thu của đúng issuer."""
    allowed = {'complete_years', 'basis_complete', 'basis_events', 'amendments', 'eps_basis_dates',
               'annual_cash_policies', 'cash_plan_evidence', 'review_scope', 'workflow_version', 'notice_ids'}
    if set(resolution) - allowed:
        raise ValueError('Trường xác nhận ledger không được hỗ trợ')
    if resolution.get('review_scope', 'selected') not in {'selected', 'all'}:
        raise ValueError('Phạm vi duyệt cổ tức không hợp lệ')
    for key in ['basis_events', 'amendments', 'eps_basis_dates', 'annual_cash_policies', 'cash_plan_evidence']:
        if not isinstance(resolution.get(key, {}), dict):
            raise ValueError('Cấu trúc xác nhận ledger không hợp lệ')
    if resolution.get('cash_plan_evidence'):
        candidates = {(str(fact['profit_year']), fact['evidence_id']) for fact in cash_plan_candidates(payload)}
        if any(not isinstance(identifier, str) or (year, identifier) not in candidates
               for year, identifier in resolution['cash_plan_evidence'].items()):
            raise ValueError('Kế hoạch DPS cần đúng năm và có trang chứng từ đã thu để đối chiếu.')
    notices = {n['notice_id']: n for n in payload['notices']}
    years = resolution.get('complete_years', [])
    if not isinstance(years, list) or len(set(years)) != len(years) or any(type(y) is not int or not payload['start_year'] <= y <= payload['end_year'] for y in years):
        raise ValueError('Năm xác nhận đầy đủ không thuộc giai đoạn thu')
    if type(resolution.get('basis_complete', False)) is not bool:
        raise ValueError('Xác nhận độ phủ sự kiện cổ phiếu phải là boolean')
    selected = resolution.get('notice_ids', [])
    if not isinstance(selected, list) or any(not isinstance(i, str) or i not in notices for i in selected) or len(set(selected)) != len(selected):
        raise ValueError('Danh sách thông báo duyệt không thuộc bộ nguồn hoặc bị trùng')
    for identifier, amendment in resolution.get('amendments', {}).items():
        if identifier not in notices or notices[identifier]['kind'] != 'amendment':
            raise ValueError('Quan hệ sửa/hủy không thuộc thông báo điều chỉnh')
        if not isinstance(amendment, dict) or set(amendment) != {'target_id', 'action'} or amendment['target_id'] not in notices or amendment['target_id'] == identifier:
            raise ValueError('Thông báo gốc phải thuộc cùng bộ nguồn')
        if amendment['action'] not in {'metadata_only', 'cancel'}:
            raise ValueError('Chỉ hỗ trợ xác nhận không đổi số/quyền hoặc hủy; bản thay số phải được trích thành revision mới')
        if notices[amendment['target_id']]['published_date'] > notices[identifier]['published_date']:
            raise ValueError('Thông báo điều chỉnh không được có trước bản gốc')
        details = amendment_details(notices[identifier])
        if notices[amendment['target_id']]['kind'] == 'amendment':
            if (amendment['action'] != 'cancel' or not details['reference_dates']
                    or notices[amendment['target_id']]['published_date'] >= notices[identifier]['published_date']):
                raise ValueError('Hủy bản điều chỉnh cần tham chiếu rõ và thứ tự ngày duy nhất')
        if details['reference_dates'] and notices[amendment['target_id']]['published_date'] not in details['reference_dates']:
            raise ValueError('Thông báo gốc không khớp ngày được dẫn trong chứng từ điều chỉnh')
        if (amendment['action'] == 'metadata_only' and details['before'] and details['after']
                and details['suggested_action'] != 'metadata_only'):
            raise ValueError('Nội dung sửa chưa được hỗ trợ xác nhận không đổi số/quyền; cần trích revision phù hợp')
    resolved, canceled = reviewed_amendments(payload, resolution)
    _, effective = financial_revisions(payload, resolved, canceled)
    notices = {i: effective.get(i, n) for i, n in notices.items()}
    for year in resolution.get('annual_cash_policies', {}):
        if (not isinstance(year, str) or not re.fullmatch(r'20\d{2}', year)
                or not payload['start_year'] <= int(year) <= payload['end_year']
                or not annual_confirmation(payload, resolution, int(year),
                                           [n for i, n in notices.items() if i not in canceled])):
            raise ValueError('Xác nhận tổng năm cần chứng từ đã thu của đúng doanh nghiệp, năm và đoạn/trang bằng chứng')
        if (resolution['annual_cash_policies'][year]['decision'] == 'no_cash_dividend'
                and any(c['profit_year'] == int(year) and int(c['dps_vnd']) > 0 for n in notices.values()
               if n['kind'] in {'cash_dividend', 'mixed'} and n['notice_id'] not in canceled for c in n['components'])):
            raise ValueError('Xác nhận không chia tiền mặt mâu thuẫn với đợt tiền mặt đang hiệu lực của năm')
    if resolution.get('workflow_version') == 2 and any(str(y) not in resolution.get('annual_cash_policies', {}) for y in years):
        raise ValueError('Duyệt số trích không tự xác nhận đủ năm; cần chọn chứng từ tổng năm')
    for identifier, event in resolution.get('basis_events', {}).items():
        if identifier not in notices or notices[identifier]['kind'] not in {'free_share_issue', 'mixed'} or not notices[identifier].get('share_ratio'):
            raise ValueError('Hệ số phải thuộc thông báo cổ phiếu miễn phí đã trích được tỷ lệ')
        if not isinstance(event, dict) or set(event) not in ({'effective_date', 'evidence_notice_id'},
                {'effective_date', 'evidence_notice_id', 'date_kind'}) or event['evidence_notice_id'] not in notices:
            raise ValueError('Mốc cơ sở phải dẫn tới tài liệu đã thu')
        when = date.fromisoformat(event['effective_date'])
        original = notices[identifier]
        evidence = notices[event['evidence_notice_id']]
        from backend.extraction.market_events import has_market_date_source
        references = {(r['url'], r['sha256']) for r in payload.get('provenance', [])}
        market_date = (has_market_date_source(evidence, references) and evidence.get('ex_date') == when.isoformat()
                       and evidence.get('record_date') == original.get('record_date'))
        if resolution.get('workflow_version') == 2:
            if (event.get('date_kind') != 'ex_date'
                    or not (market_date or field_date(evidence.get('effective_source_text', evidence.get('source_text', '')),
                                  r'Ngày (?:giao dịch không hưởng quyền|không hưởng quyền|GDKHQ)') == when.isoformat())
                    or evidence.get('record_date') != original.get('record_date')):
                raise ValueError('Điều chỉnh DPS cần ngày GDKHQ có nguồn của đúng đợt; không dùng ngày hạch toán thay thế')
        pattern = rf'(?<!\d)0?{when.day}/0?{when.month}/{when.year}(?!\d)'
        if not market_date and not re.search(pattern, evidence.get('effective_source_text', evidence.get('source_text', ''))):
            raise ValueError('Ngày cơ sở chưa xuất hiện trong nội dung nguồn được tham chiếu')
        if not original['record_date'] or not (when.isoformat() <= original['record_date'] if event.get('date_kind') == 'ex_date'
                                               else original['record_date'] <= when.isoformat()) or when.isoformat() > payload['as_of']:
            raise ValueError('Mốc cơ sở nằm ngoài khoảng quyền/ngày chốt')
    if resolution.get('basis_complete'):
        _, canceled = reviewed_amendments(payload, resolution)
        if any(e['evidence_notice_id'] in canceled for e in resolution.get('basis_events', {}).values()):
            raise ValueError('Không dùng chứng từ đã hủy để xác nhận mốc cổ phiếu')
        if not payload.get('catalog_complete') or payload['pages_visited'] != payload['expected_pages']:
            raise ValueError('Chưa thu đủ danh mục để xác nhận phạm vi sự kiện cổ phiếu')
    if resolution.get('eps_basis_dates'):
        raise ValueError('Không dùng ngày nhập tay để xác nhận cơ sở EPS; phải đối chiếu thuyết minh và phiên bản BCTC')
    return resolution
