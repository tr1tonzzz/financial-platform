"""Ánh xạ bảng PDF/OCR bằng nhãn, cột kỳ và hình học, không có mẫu theo mã CK.

Không sửa kết quả OCR. Ô chuẩn hóa giữ kèm text, crop và vị trí gốc; ô không
đọc duy nhất được giữ thiếu để duyệt, không đổi dấu gạch hoặc vùng trống thành 0.
"""
import hashlib
import json
from pathlib import Path
import re
from statistics import median
from difflib import SequenceMatcher

from .parser import amount, center, classify, columns, document_context, header_entries, norm, unit
from .statements import parse_statements, line_unit_kind
from backend.metrics import OUTFLOWS

MIN_LABEL_SIMILARITY = .94


def pdf_label_match(label, alias):
    """Dung sai chữ của nhãn dài; mã dòng và ô số vẫn phải khớp riêng.

    Không dùng để sửa chữ số, nhận cột hoặc tự duyệt. Lưu dấu gần khớp để
    người duyệt kiểm PDF thay vì âm thầm sửa nhãn OCR.
    """
    text, expected = norm(label), norm(alias)
    if expected in text:
        return True
    return len(expected) >= 20 and SequenceMatcher(None, text, expected, autojunk=False).ratio() >= MIN_LABEL_SIMILARITY


def pdf_statement_kind(page):
    """Mã biểu mẫu và phần tiêu đề độc lập bổ trợ khi OCR hỏng cuối tiêu đề."""
    headers = [norm(e['text']) for e in header_entries(page)]
    forms = {kind for code,kind in [('01','balance_sheet'),('02','income_statement'),('03','cash_flow_statement')]
             if any(re.search(r'mausob'+code+r'dn', h) for h in headers)}
    if any(re.search(r'mausob09dn', h) for h in headers):
        return None
    kind = classify(page)
    if kind is not None:
        return kind if not forms or kind in forms else None
    if len(forms) == 1:
        kind = next(iter(forms))
        stems = {'income_statement':'baocaoketquahoatdong', 'cash_flow_statement':'baocaoluuchuyen',
                 'balance_sheet':'bangcandoi'}
        if any(h.startswith(stems[kind]) for h in headers):
            return kind
    return None


def pdf_number(raw):
    """Chỉ nhận số nguyên/nhóm nghìn đầy đủ; giữ nguyên chuỗi OCR trong proof."""
    text = raw.strip()
    if re.fullmatch(r'-?\d{1,3}(?:[., ]\d{3})+|\(\d{1,3}(?:[., ]\d{3})+\)', text):
        text = re.sub(r'[., ]', '', text)
    return amount(text)


def cell_entries(page, y, height, cols, max_y_distance=None):
    spacing = abs(cols['current']['x'] - cols['comparative']['x'])
    found = {r: [] for r in cols}
    for entry in page['entries']:
        tolerance = max(height, entry['bbox'][3]-entry['bbox'][1])*.70
        if abs(center(entry)[1]-y) > (min(tolerance, max_y_distance) if max_y_distance is not None else tolerance):
            continue
        if center(entry)[0] < min(c['x'] for c in cols.values())-spacing*.45:
            continue
        choices = [entry]
        if pdf_number(entry['text']) is None:
            splits = [(entry['text'][:m.start()].strip(), entry['text'][m.end():].strip())
                      for m in re.finditer(r'\s+', entry['text'])]
            splits = [parts for parts in splits if all(pdf_number(t) is not None for t in parts)]
            # Chỉ tách một vùng phủ cả hai cột thành hai số độc lập hợp lệ.
            if (len(splits) == 1
                    and entry['bbox'][0] < min(c['x'] for c in cols.values())
                    and entry['bbox'][2] > max(c['x'] for c in cols.values())):
                tokens = splits[0]
                choices = [{**entry, 'text': token, 'selection_x': x, 'token_index': i}
                           for i, (token, x) in enumerate(zip(tokens, sorted(c['x'] for c in cols.values()), strict=True))]
        for candidate in choices:
            x = candidate.get('selection_x', center(candidate)[0])
            for role, col in cols.items():
                if abs(x-col['x']) < spacing*.45:
                    found[role].append(candidate)
    output = {}
    for role, entries in found.items():
        entries.sort(key=lambda e: abs(center(e)[1]-y))
        # Các hàng sít nhau có thể cùng lọt cửa sổ. Chỉ chọn hàng gần rõ rệt;
        # hai vùng cùng hàng/cùng cột vẫn là mơ hồ, không lấy vùng đầu tiên.
        output[role] = (entries[0] if entries and (len(entries) == 1 or
                        abs(center(entries[1])[1]-y)-abs(center(entries[0])[1]-y) > height*.25) else None)
    return output


def row_label(page, y, height, cols, lower, upper):
    spacing = abs(cols['current']['x']-cols['comparative']['x'])
    left = min(c['x'] for c in cols.values())-spacing*.45
    return [e for e in sorted(page['entries'], key=lambda e: (center(e)[1], e['bbox'][0]))
            if center(e)[0] < left and any(c.isalpha() for c in e['text'])
            and max(lower, y-height*1.5) < center(e)[1] < min(upper, y+height*1.5)]


def statement_cells(page, anchor, next_anchor, cols):
    """Dòng nhiều dòng chữ có thể đặt số dưới mã; vẫn giới hạn trước mã kế.

    Chỉ dùng hàng số duy nhất trong khối của mã hiện tại, không kéo số của
    mã tiếp theo lên hoặc bỏ qua hai ứng viên cùng cột.
    """
    y = center(anchor)[1]
    height = anchor['bbox'][3] - anchor['bbox'][1]
    cells = cell_entries(page, y, height, cols)
    if all(c is not None and pdf_number(c['text']) is not None for c in cells.values()):
        return cells
    upper = min(y + height * 3, next_anchor['bbox'][1] if next_anchor else page['image_height'])
    ys = sorted({center(e)[1] for e in page['entries'] if y <= center(e)[1] < upper
                 and (pdf_number(e['text']) is not None or re.search(r'\)\s+\(', e['text']))
                 and center(e)[0] > min(c['x'] for c in cols.values())})
    candidates = []
    for candidate_y in ys:
        selected = cell_entries(page, candidate_y, height, cols, height * .6)
        if all(e is not None and pdf_number(e['text']) is not None for e in selected.values()):
            identity = tuple((e['bbox'][0], e['bbox'][1], e['text']) for e in selected.values())
            if identity not in [key for key, _ in candidates]: candidates.append((identity, selected))
    return candidates[0][1] if len(candidates) == 1 else cells


def subtotal_eps_evidence(proof):
    """Kiểm quy tắc ánh xạ dòng tổng không nhãn; không dựa vào EPS để chọn số."""
    context = proof.get('subtotal_context') or {}
    prior = norm(' '.join(e['text'] for e in context.get('prior_labels', [])))
    shares = norm(' '.join(e['text'] for e in context.get('share_labels', [])))
    titles = norm(' '.join(e['text'] for e in context.get('titles', [])))
    return ('laicobantrencophieu' in titles and 'loinhuan' in prior
            and ('quy' in prior or 'thulao' in prior or 'cotucuudai' in prior)
            and 'cophieu' in shares and 'binhquan' in shares
            and bool(context.get('unit_entries'))
            and bool(proof.get('cells')))


def eps_subtotal(page, rows, start, end, title):
    shares = [r for r in rows if r['fact_code'] == 'weighted_average_ordinary_shares']
    if len(shares) != 1 or any(r['fact_code'] == 'eps_earnings' for r in rows):
        return None
    share_proof = shares[0]['pdf_evidence']
    share_labels = share_proof['label_entries']
    upper = min(e['bbox'][1] for e in share_labels)
    cols = share_proof['headers']
    lower = max(e['bbox'][3] for c in cols.values() for e in c['entries'])
    labels = [e for e in page['entries'] if max(start, lower) < center(e)[1] < min(upper, end)
              and center(e)[0] < min(c['x'] for c in cols.values()) and any(c.isalpha() for c in e['text'])]
    units = [e for e in page['entries'] if start < center(e)[1] < upper
             and (norm(e['text']) in {'vnd', 'dong', 'dongvietnam'} or '(vnd)' in e['text'].lower())]
    candidates = {}
    for e in page['entries']:
        if not lower < center(e)[1] < upper or pdf_number(e['text']) is None:
            continue
        height = e['bbox'][3] - e['bbox'][1]
        if any(abs(center(label)[1] - center(e)[1]) <= height * .8 for label in labels):
            continue
        cells = cell_entries(page, center(e)[1], height, cols, height * .6)
        if any(v is None or pdf_number(v['text']) is None for v in cells.values()):
            continue
        key = tuple((v['text'], tuple(v['bbox'])) for v in cells.values())
        proof = {'pdf_page_index': page['pdf_page_index'], 'cells': cells, 'headers': cols,
                 'label_entries': [], 'subtotal_context': {'titles': [title], 'share_labels': share_labels,
                 'prior_labels': [v for v in labels if center(v)[1] < center(e)[1]], 'unit_entries': units}}
        if subtotal_eps_evidence(proof): candidates[key] = proof
    if len(candidates) != 1:
        return None
    proof = next(iter(candidates.values()))
    return {'position': len(rows), 'code': f'NOTE{len(rows)}',
            'label': 'Tử số EPS (ánh xạ dòng tổng không có nhãn)', 'label_origin': 'eps_subtotal_layout',
            'fact_code': 'eps_earnings', 'unit_kind': 'unspecified', 'note': '',
            'cells': [str(pdf_number(proof['cells'][r]['text'])) for r in ['current', 'comparative']],
            'validation_status': 'source_unreviewed', 'pdf_evidence': proof}


def code_anchors(page, cols):
    """Cột mã lấy từ header và cụm mã quan sát được, không từ tọa độ đặt sẵn."""
    spacing = abs(cols['current']['x']-cols['comparative']['x'])
    entries = [e for e in page['entries'] if re.fullmatch(r'\d{2,3}[ab]?', e['text'].strip())
               and center(e)[0] < min(c['x'] for c in cols.values())-spacing*.45
               and center(e)[1] < page['image_height']*.95]
    if not entries:
        return []
    height = median(e['bbox'][3]-e['bbox'][1] for e in entries)
    groups = []
    for e in sorted(entries, key=lambda e: center(e)[0]):
        if not groups or center(e)[0]-median(center(v)[0] for v in groups[-1]) > height:
            groups.append([])
        groups[-1].append(e)
    headers = [e for e in header_entries(page) if norm(e['text']).startswith('ma') and len(norm(e['text'])) < 20]
    group = (min(groups, key=lambda g: min(abs(median(center(e)[0] for e in g)-h['bbox'][0]) for h in headers))
             if headers else max(groups, key=len))
    x = median(center(e)[0] for e in group)
    merged = []
    for e in page['entries']:
        match = re.search(r'\s(\d{2,3}[ab]?)$', e['text'].strip())
        if (match and any(c.isalpha() for c in e['text']) and abs(e['bbox'][2]-x) < height*2
                and center(e)[1] < page['image_height']*.95):
            merged.append({**e, 'text': match[1], 'merged_source_text': e['text']})
    return sorted([*group, *merged], key=lambda e: center(e)[1])


def eps_note_fact(label, definition=''):
    """Nhận dòng kết quả EPS trong bảng thuyết minh; không coi riêng một quỹ là tổng điều chỉnh."""
    text = norm(label)
    if 'cophieu' in text and 'binhquan' in text and ('giaquyen' in text or 'binhquangiaquyen' in norm(definition)):
        return 'weighted_average_ordinary_shares'
    if 'loinhuan' in text and ('phanbochocodongsohuucophieuphothong' in text
                              or ('codongphothong' in text and 'saukhitrichquy' in text)):
        return 'eps_earnings'
    return None


def note_columns(page, y, year, minimum_y):
    """Dùng cặp header gần nhất phía trên dòng, kể cả bảng nằm giữa trang."""
    candidates = {'current': [], 'comparative': []}
    for e in page['entries']:
        if not minimum_y < center(e)[1] < y:
            continue
        text = norm(e['text'])
        role = ('current' if text in {str(year), f'nam{year}', 'namnay'} else
                'comparative' if text in {str(year-1), f'nam{year-1}', 'namtruoc'} else None)
        if role:
            candidates[role].append(e)
    if not all(candidates.values()):
        return None
    headers = {r: max(es, key=lambda e: center(e)[1]) for r, es in candidates.items()}
    if abs(center(headers['current'])[1]-center(headers['comparative'])[1]) > max(
            e['bbox'][3]-e['bbox'][1] for e in headers.values())*2:
        return None
    cols = {r: {'x': center(e)[0], 'entries': [e]} for r, e in headers.items()}
    return cols if abs(cols['current']['x']-cols['comparative']['x']) > page['image_width']*.08 else None


def parse_eps_notes(pages, year):
    """Chỉ đọc bảng nằm sau tiêu đề EPS; loại bảng ba cột trình bày lại riêng."""
    output = []
    for page in pages:
        if pdf_statement_kind(page) is not None:
            continue
        titles = [e for e in page['entries'] if re.fullmatch(r'(?:\d+)?laicobantrencophieu', norm(e['text']))]
        for title in titles:
            start = title['bbox'][3]
            ends = [e['bbox'][1] for e in page['entries'] if e['bbox'][1] > start
                    and norm(e['text']) in {'solieubaocao', 'solieubaocaotruocday'}]
            end = min(ends) if ends else page['image_height']
            definition_entries = [e for e in page['entries'] if start < e['bbox'][1] < end
                                  and 'binhquangiaquyen' in norm(e['text'])]
            rows = []
            for entry in page['entries']:
                if not start < entry['bbox'][1] < end or pdf_number(entry['text']) is None:
                    continue
                if norm(entry['text']) in {str(year), str(year-1)}:
                    continue
                cols = note_columns(page, center(entry)[1], year, start)
                if cols is None:
                    continue
                height = entry['bbox'][3]-entry['bbox'][1]
                cells = cell_entries(page, center(entry)[1], height, cols)
                if any(e is None or pdf_number(e['text']) is None for e in cells.values()):
                    continue
                spacing = abs(cols['current']['x']-cols['comparative']['x'])
                numbers = [e for e in page['entries'] if pdf_number(e['text']) is not None
                           and center(e)[0] > min(c['x'] for c in cols.values())-spacing
                           and abs(center(e)[1]-center(entry)[1]) < height*.70]
                if len(numbers) > 2:
                    continue
                labels = row_label(page, center(entry)[1], height, cols, start, end)
                if not any(e['bbox'][1] <= entry['bbox'][3] for e in labels):
                    # Tổng tiền không có nhãn không được nhận nhãn của dòng
                    # số cổ phiếu nằm phía dưới chỉ vì khoảng cách gần nhau.
                    continue
                if any('laicobantrencophieu' in norm(e['text']) and abs(center(e)[1]-center(entry)[1]) < height
                       for e in labels):
                    continue
                label = ' '.join(e['text'] for e in labels)
                fact = eps_note_fact(label, ' '.join(e['text'] for e in definition_entries))
                if re.search(r'nghin|trieu', norm(label)):
                    # Chưa hỗ trợ số cổ phiếu hoặc tử số EPS theo bội số ở
                    # thuyết minh; không tự coi đó là đồng/cổ phiếu đơn lẻ.
                    continue
                if not fact or any(r['fact_code'] == fact and r['pdf_evidence']['cells'] == cells for r in rows):
                    continue
                unit_entries = [e for e in page['entries'] if start < center(e)[1] <= center(entry)[1]
                                and norm(e['text']) in {'vnd', 'dong', 'dongvietnam'}]
                if fact == 'eps_earnings' and not unit_entries and 'vnd' not in norm(label):
                    continue
                rows.append({'position': len(rows), 'code': f'NOTE{len(rows)}', 'label': label, 'note': '',
                             'fact_code': fact, 'unit_kind': 'shares' if fact.endswith('shares') else 'unspecified',
                             'cells': [str(pdf_number(cells[r]['text'])) for r in ['current', 'comparative']],
                             'numeric_values': [str(pdf_number(cells[r]['text'])) for r in ['current', 'comparative']],
                             'validation_status': 'source_unreviewed',
                             'pdf_evidence': {'pdf_page_index': page['pdf_page_index'], 'row_label': label,
                                              'label_entries': labels, 'cells': cells, 'headers': cols,
                                              'unit_entries': unit_entries, 'definition_entries': definition_entries}})
            subtotal = eps_subtotal(page, rows, start, end, title)
            if subtotal: rows.append(subtotal)
            if rows:
                cols = rows[0]['pdf_evidence']['headers']
                prior_header = cols['comparative']['entries'][0]
                definition = [e for e in page['entries'] if start < e['bbox'][1] <
                              min(v['bbox'][1] for c in cols.values() for v in c['entries'])]
                definition_text = norm(' '.join(e['text'] for e in definition))
                adjustment_policy = ({'fiscal_year': year, 'method': 'annual_bonus_restatement',
                                      'entries': definition, 'pdf_page_index': page['pdf_page_index']}
                                     if all(s in definition_text for s in ['dieuchinh', 'cophieuthuong', 'trongnam']) else None)
                restatement = [e for e in page['entries'] if any(s in norm(e['text']) for s in ['dieuchinhlai', 'trinhbaylai'])
                               and abs(center(e)[1] - center(prior_header)[1]) < (e['bbox'][3]-e['bbox'][1])*3
                               and abs(center(e)[0] - center(prior_header)[0]) < abs(cols['current']['x'] - cols['comparative']['x']) * .7]
                output.append({'key': f'EPS-NOTE-{page["pdf_page_index"]+1}', 'statement_type': 'eps_note',
                               'headers': ['Chỉ tiêu', 'Mã số', 'Thuyết minh', 'Năm nay', 'Năm trước'],
                               'columns': [{'position': i, 'label': str(year-i), 'column_role': role,
                                            'fiscal_year': year-i, 'basis': 'annual', 'period_kind': 'duration',
                                            'period_start': f'{year-i}-01-01', 'period_end': f'{year-i}-12-31'}
                                           for i, role in enumerate(['current', 'comparative'])],
                               'metadata': {'applicable': True, 'unit_evidence': {'unit': 'VND', 'method': 'pdf_explicit_unit'},
                                            'extraction_method': 'paddle_detection_vietocr', 'pdf_pages': [page['pdf_page_index']],
                                            'comparative_restatement': {'fiscal_year': year-1, 'entries': restatement,
                                                'pdf_page_index': page['pdf_page_index']} if restatement else None,
                                            'share_adjustment_policy': adjustment_policy},
                               'lines': rows})
    return output


def parse_pdf_statements(pages, source):
    context = document_context(pages, source)
    tables, proofs, errors = {}, {}, []
    methods = set()
    for page in pages:
        kind = pdf_statement_kind(page)
        if not kind:
            continue
        try:
            header_text = norm(' '.join(e['text'] for e in header_entries(page)))
            if re.search(r'(?:choquy|quy[1-4]|quyiv|quyiii|quyii|quyi|bannien|6thang)', header_text):
                raise ValueError('Statement is not an annual period')
            raw_unit, units = unit(page)
            if not raw_unit:
                raise ValueError('Missing/ambiguous statement unit')
            cols = columns(page, kind, source['fiscal_year'])
            if kind == 'cash_flow_statement':
                text = norm(' '.join(e['text'] for e in header_entries(page)))
                method = 'indirect' if 'giantiep' in text else 'direct' if 'tructiep' in text else None
                if method is None:
                    # Điểm xuất phát LNTT phân biệt biểu mẫu gián tiếp, kể cả
                    # PDF không ghi tên phương pháp ở tiêu đề như biểu mẫu SSC.
                    anchors = code_anchors(page, cols)
                    first = [e for e in anchors if e['text'] == '01']
                    if len(first) == 1:
                        e = first[0]
                        label = norm(' '.join(v['text'] for v in row_label(
                            page, center(e)[1], e['bbox'][3]-e['bbox'][1], cols, 0, page['image_height'])))
                        if 'loinhuantruocthue' in label or 'loinhuanketoantruocthue' in label:
                            method = 'indirect'
                if method:
                    methods.add(method)
                kind = 'cash_flow_indirect' if method == 'indirect' else 'cash_flow_direct' if method == 'direct' else 'cash_flow_unknown'
            key = {'balance_sheet': 'BCDKT', 'income_statement': 'KQKD',
                   'cash_flow_indirect': 'LCTT-GT', 'cash_flow_direct': 'LCTT-TT'}.get(kind, 'LCTT-UNKNOWN')
            headers = ['Chỉ tiêu', 'Mã số', 'Thuyết minh'] + (
                ['Số cuối kỳ', 'Số đầu kỳ'] if kind == 'balance_sheet' else ['Kỳ này Năm nay', 'Kỳ này Năm trước'])
            table = tables.setdefault(key, {'statement_type': kind, 'headers': headers, 'rows': []})
            proof = proofs.setdefault(key, {'unit': raw_unit, 'unit_entries': units, 'pdf_pages': [], 'lines': []})
            if raw_unit != proof['unit']:
                raise ValueError('Conflicting units between statement pages')
            proof['pdf_pages'].append(page['pdf_page_index'])
            anchors = code_anchors(page, cols)
            for i, anchor in enumerate(anchors):
                y, height = center(anchor)[1], anchor['bbox'][3]-anchor['bbox'][1]
                labels = row_label(page, y, height, cols,
                                   (center(anchors[i-1])[1]+y)/2 if i else 0,
                                   (center(anchors[i+1])[1]+y)/2 if i+1 < len(anchors) else page['image_height'])
                label = ' '.join(e['text'] for e in labels)
                if anchor.get('merged_source_text') and anchor['merged_source_text'] not in label:
                    label = anchor['merged_source_text']
                if not label:
                    continue
                cells = statement_cells(page, anchor, anchors[i+1] if i+1 < len(anchors) else None, cols)
                table['rows'].append({'position': len(table['rows']), 'code': anchor['text'].strip(),
                                      'label': label, 'note': '',
                                      'cells': [str(pdf_number(cells[r]['text'])) if cells[r] is not None
                                                and pdf_number(cells[r]['text']) is not None else ''
                                                for r in ['current', 'comparative']]})
                proof['lines'].append({'pdf_page_index': page['pdf_page_index'], 'anchor': anchor,
                                       'label_entries': labels, 'cells': cells, 'headers': cols,
                                       'unit_entries': units})
            if kind.startswith('cash_flow_'):
                for rule in OUTFLOWS.values():
                    if any(r['code'] == rule['code'] for r in table['rows']):
                        continue
                    labels = [e for e in page['entries'] if any(norm(a) in norm(e['text']) for a in rule['pdf_aliases'])
                              and center(e)[0] < min(c['x'] for c in cols.values())]
                    if len(labels) != 1:
                        continue
                    anchor = labels[0]
                    cells = cell_entries(page, center(anchor)[1], anchor['bbox'][3]-anchor['bbox'][1], cols)
                    if any(e is None or pdf_number(e['text']) is None for e in cells.values()):
                        continue
                    # Mã chuẩn do ánh xạ nhãn nghiệp vụ, không giả là mã đã OCR.
                    table['rows'].append({'position': len(table['rows']), 'code': rule['code'],
                                          'code_origin': 'business_label', 'label': anchor['text'], 'note': '',
                                          'cells': [str(pdf_number(cells[r]['text'])) for r in ['current', 'comparative']]})
                    proof['lines'].append({'pdf_page_index': page['pdf_page_index'], 'anchor': anchor,
                                           'label_entries': labels, 'cells': cells, 'headers': cols,
                                           'unit_entries': units, 'code_origin': 'business_label'})
        except ValueError as exc:
            errors.append({'pdf_page_index': page['pdf_page_index'], 'reason': str(exc)})
    method = next(iter(methods)) if len(methods) == 1 else None
    if method and 'LCTT-UNKNOWN' in tables:
        key = 'LCTT-GT' if method == 'indirect' else 'LCTT-TT'
        continuation, continuation_proof = tables.pop('LCTT-UNKNOWN'), proofs.pop('LCTT-UNKNOWN')
        target = tables.setdefault(key, {**continuation, 'statement_type': f'cash_flow_{method}', 'rows': []})
        target_proof = proofs.setdefault(key, {**continuation_proof, 'pdf_pages': [], 'lines': []})
        target['rows'].extend(continuation['rows'])
        target_proof['lines'].extend(continuation_proof['lines'])
        target_proof['pdf_pages'].extend(continuation_proof['pdf_pages'])
    for key, table in tables.items():
        paired = sorted(zip(table['rows'], proofs[key]['lines'], strict=True),
                        key=lambda pair:(pair[1]['pdf_page_index'], pair[1]['anchor']['bbox'][1]))
        unique, evidence = [], []
        for row, proof in paired:
            existing = [i for i,r in enumerate(unique) if r['code'] == row['code']]
            if (len(existing) == 1 and unique[existing[0]]['cells'] == row['cells']
                    and all('mang' in norm(label) and 'trang' in norm(label)
                            for label in [row['label'], unique[existing[0]]['label']])):
                evidence[existing[0]].setdefault('carryover_locations', []).append(proof)
                continue
            row['position'] = len(unique)
            unique.append(row)
            evidence.append(proof)
        table['rows'], proofs[key]['lines'] = unique, evidence
    payload = {'ticker': source['ticker'], 'fiscal_year': source['fiscal_year'], 'scope': source['scope'],
               'context': {**context, 'cash_flow_method': method, 'fields': []}, 'tables': tables}
    rows, statements, summary = parse_statements(payload, statement_units={
        key: {'unit': p['unit'], 'method': 'pdf_explicit_unit', 'entries': p['unit_entries']}
        for key, p in proofs.items()}, label_matcher=pdf_label_match)
    for table in statements:
        proof = proofs[table['key']]
        table['metadata'].update(unit_evidence={'unit': proof['unit'], 'method': 'pdf_explicit_unit',
                                                'entries': proof['unit_entries']},
                                 extraction_method='paddle_detection_vietocr', pdf_pages=proof['pdf_pages'])
        for line, evidence in zip(table['lines'], proof['lines'], strict=True):
            line['pdf_evidence'] = evidence
            line['unit_kind'] = line_unit_kind(line['label'])
            if table['statement_type'] == 'income_statement' and line['code'] == '70' and 'laicobantrencophieu' in norm(line['label']):
                line['unit_kind'] = 'per_share'
                if re.search(r'laicobantrencophieu.*(?:vnd|dong)', norm(line['label'])):
                    line['per_share_unit'] = 'VND/share'
    for row in rows:
        evidence = row.get('evidence')
        if evidence is None:
            continue
        table = next(t for t in statements if t['key'] == evidence['statement_key'])
        line = table['lines'][evidence['row_position']]
        evidence.update(line['pdf_evidence'], extraction_method='paddle_detection_vietocr',
                        raw_unit=table['metadata']['unit_evidence']['unit'],
                        unit_evidence=table['metadata']['unit_evidence'])
        current = line['pdf_evidence']['cells'].get('current')
        from .parser import RULES
        aliases = RULES[row['metric_code']][2]
        if not any(norm(a) in norm(line['label']) for a in aliases):
            line['label_match'] = 'approximate_requires_review'
            evidence['label_match'] = 'approximate_requires_review'
        if current is not None:
            evidence.update(raw_value=current['text'], bbox=current['bbox'], confidence=current.get('confidence'),
                            crop_sha256=current['crop_sha256'], bbox_precision='whole_merged_row' if 'token_index' in current else 'single_region')
    statements.extend(parse_eps_notes(pages, source['fiscal_year']))
    eps = [r for t in statements if t['statement_type'] == 'income_statement' for r in t['lines']
           if r['code'] == '70' and r['unit_kind'] == 'per_share'
           and (t['metadata']['unit_evidence']['unit'] == 'VND' or r.get('per_share_unit') == 'VND/share')]
    summary.update(context=context, all_pages_processed=sorted(p['pdf_page_index'] for p in pages) == list(range(source['pdf_pages'])), pdf_pages=source['pdf_pages'],
                   extraction_method='paddle_detection_vietocr', layout_errors=errors,
                   statement_counts={t['key']: len(t['lines']) for t in statements},
                   eps_present=len(eps) == 1 and bool(eps[0]['cells'][0]),
                   eps_note_facts=sorted({r['fact_code'] for t in statements if t['statement_type'] == 'eps_note' for r in t['lines']}))
    summary['primary_ready'] = (context['verified'] and summary['all_pages_processed'] and not errors
                                and summary['present_count'] == 6 and summary['eps_present'] and method is not None
                                and not any(c['status'] == 'fail' for c in summary['balance_checks'])
                                and not any(c['status'] == 'different' for c in summary['period_checks']))
    return rows, statements, summary


def inspect_pdf(work_dir, settings):
    """Đánh giá trên OCR thực; chỉ ghi kết quả do parser chạy, chưa ghi DB/duyệt."""
    work = settings.processing_directory(work_dir)
    source = json.loads((work/'source.json').read_text(encoding='utf-8'))
    pdf = (settings.workspace/source['path']).resolve()
    if not pdf.is_relative_to((settings.workspace/'data/raw').resolve()) or hashlib.sha256(pdf.read_bytes()).hexdigest() != source['sha256']:
        raise ValueError('PDF identity mismatch')
    pages = [json.loads(p.read_text(encoding='utf-8')) for p in sorted((work/'ocr').glob('page-*.json'))]
    if ({p['pdf_page_index'] for p in pages} != set(range(source['pdf_pages']))
            or any(p['document_sha256'] != source['sha256'] or p['engine'] != 'PaddleDetection+VietOCR' for p in pages)):
        raise ValueError('Chưa đủ OCR của toàn bộ PDF đúng nguồn')
    rows, statements, summary = parse_pdf_statements(pages, source)
    summary['parser_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    summary['ocr_code_sha256'] = sorted({p.get('recognizer_code_sha256') for p in pages})
    for name, value in [('pdf-candidates', rows), ('pdf-statements', statements), ('pdf-check', summary)]:
        (work/f'{name}.json').write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    return summary
