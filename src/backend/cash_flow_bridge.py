"""Cầu nối LNTT → CFO từ mẫu SSC gián tiếp, có kiểm tổng và nguồn từng ô.

Mã 08 là subtotal kiểm tra, không cộng cùng các dòng 01–07. Giữ nguyên
dấu nguồn; dòng phải thu đã là ảnh hưởng tiền, không đảo dấu lần nữa.
"""
from decimal import Decimal, localcontext

from backend.analytics import result
from backend.extraction.normalization import UNIT_MULTIPLIERS
from backend.financial_derivations import FACTS, read_fact, statement_source_kind

FORMULA_VERSION = 'ssc-indirect-cfo-v1'
# Từ điển theo mẫu B03-DN gián tiếp; không dùng mã dòng để bỏ qua tên sai.
LINES = {
    '01': ('Lợi nhuận trước thuế', 'start', 'profit', ('Lợi nhuận trước thuế',)),
    '02': ('Khấu hao', 'leaf', 'adjustments', ('Khấu hao TSCĐ và BĐSĐT', 'Khấu hao tài sản cố định và bất động sản đầu tư')),
    '03': ('Các khoản dự phòng', 'leaf', 'adjustments', ('Các khoản dự phòng',)),
    '04': ('Điều chỉnh chênh lệch tỷ giá', 'leaf', 'adjustments', ('Lãi, lỗ chênh lệch tỷ giá hối đoái do đánh giá lại các khoản mục tiền tệ có gốc ngoại tệ',)),
    '05': ('Điều chỉnh lãi/lỗ đầu tư', 'leaf', 'adjustments', ('Lãi, lỗ từ hoạt động đầu tư',)),
    '06': ('Điều chỉnh chi phí lãi vay', 'leaf', 'adjustments', ('Chi phí lãi vay',)),
    '07': ('Các khoản điều chỉnh khác', 'leaf', 'adjustments', ('Các khoản điều chỉnh khác',)),
    '08': ('Lợi nhuận trước thay đổi vốn lưu động', 'subtotal', 'adjustments', ('Lợi nhuận từ hoạt động kinh doanh trước thay đổi vốn lưu động',)),
    '09': ('Ảnh hưởng các khoản phải thu', 'leaf', 'working_capital', ('Tăng, giảm các khoản phải thu',)),
    '10': ('Ảnh hưởng hàng tồn kho', 'leaf', 'working_capital', ('Tăng, giảm hàng tồn kho',)),
    '11': ('Ảnh hưởng các khoản phải trả', 'leaf', 'working_capital', ('Tăng, giảm các khoản phải trả (Không kể lãi vay phải trả, thuế thu nhập doanh nghiệp phải nộp)',)),
    '12': ('Ảnh hưởng chi phí trả trước', 'leaf', 'working_capital', ('Tăng, giảm chi phí trả trước',)),
    '13': ('Ảnh hưởng chứng khoán kinh doanh', 'leaf', 'working_capital', ('Tăng, giảm chứng khoán kinh doanh',)),
    '14': ('Tiền lãi vay đã trả', 'leaf', 'other_cash', ('Tiền lãi vay đã trả',)),
    '15': ('Thuế TNDN đã nộp', 'leaf', 'other_cash', ('Thuế thu nhập doanh nghiệp đã nộp',)),
    '16': ('Tiền thu khác từ HĐKD', 'leaf', 'other_cash', ('Tiền thu khác từ hoạt động kinh doanh',)),
    '17': ('Tiền chi khác cho HĐKD', 'leaf', 'other_cash', ('Tiền chi khác cho hoạt động kinh doanh',)),
    '20': ('CFO báo cáo', 'total', 'cfo', FACTS['cfo'][4]),
}
GROUPS = {
    'adjustments': 'Điều chỉnh phi tiền, đầu tư và lãi vay',
    'working_capital': 'Thay đổi vốn lưu động',
    'other_cash': 'Lãi vay, thuế và dòng tiền khác',
}
OPERANDS = [code for code, (_, role, _, _) in LINES.items() if role in {'start', 'leaf'}]


def _derived(cells, formula, *, subtract=False):
    missing = next((c.get('reason') or 'missing_value' for c in cells.values() if c['value'] is None), None)
    values = [Decimal(c['value']) for c in cells.values()] if not missing else []
    value = (values[0] - values[1] if subtract else sum(values)) if values else None
    approved = all(c.get('review_status') == 'approved' for c in cells.values())
    return result(value, missing, unit='VND', formula=formula, operands=list(cells), value_origin='calculated',
                  status='unavailable' if value is None else 'available' if approved else 'preview',
                  review_status='approved' if approved else 'source_unreviewed')


def _check(reported, calculated, terms):
    residual = _derived({'reported': reported, 'calculated': calculated}, 'reported - calculated', subtract=True)
    if residual['value'] is None:
        return {'status': 'unavailable', 'residual': residual, 'tolerance_vnd': None}
    # Giới hạn sai số khi giả định làm tròn gần nhất theo độ chính xác từng ô.
    # VND nguyên được đối chiếu chính xác; không dùng ngưỡng % che sai lệch.
    bound = Decimal(0)
    for cell in [*terms, reported]:
        evidence = cell.get('evidence') or {}
        multiplier = UNIT_MULTIPLIERS.get((evidence.get('unit_evidence') or {}).get('unit'), 1)
        if multiplier == 1:
            continue
        raw = next((c['used_value'] for c in evidence.get('columns', []) if c.get('used_value', '').strip()), '')
        places = len(raw.strip().strip('()').split('.')[1]) if '.' in raw else 0
        bound += Decimal(multiplier) / (Decimal(10) ** places) / 2
    amount = abs(Decimal(residual['value']))
    return {'status': 'matched' if amount == 0 else 'within_rounding_bound' if amount <= bound else 'different',
            'residual': residual, 'tolerance_vnd': format(bound, 'f')}


def _source_issue(report, method):
    if report is None:
        return 'missing_report'
    if statement_source_kind(report) != 'ssc_table':
        return 'unsupported_statement_source'
    if method == 'direct':
        return 'direct_cash_flow_method'
    if method != 'indirect':
        return 'unresolved_cash_flow_method'
    return None


def _bridge(report, mode, year):
    method = (report.get('processing') or {}).get('cash_flow_method') if report else None
    reason = _source_issue(report, method)
    lines = {}
    for code, (label, role, group, aliases) in LINES.items():
        cell = (result(reason=reason, unit='VND') if reason else read_fact(
            report, 'bridge_' + code, mode, year, definition=(label, 'cash_flow', code, 'VND', aliases)))
        lines[code] = {**cell, 'label': label, 'role': role, 'group': group,
                       'parent': '08' if code in OPERANDS and int(code) <= 7 else '20' if role == 'leaf' else None}
    groups = {key: {**_derived({c: lines[c] for c in OPERANDS if lines[c]['group'] == key}, 'sum(signed_source_lines)'),
                    'label': label} for key, label in GROUPS.items()}
    calculated = _derived({c: lines[c] for c in OPERANDS}, '01 + 02..07 + 09..17')
    subtotal_terms = {c: lines[c] for c in OPERANDS if int(c) <= 7}
    subtotal = _check(lines['08'], _derived(subtotal_terms, '01 + 02..07'), list(subtotal_terms.values()))
    reconciliation = _check(lines['20'], calculated, [lines[c] for c in OPERANDS])
    issues = [{'code': c, 'label': cell['label'], 'reason': cell['reason']} for c, cell in lines.items() if cell['value'] is None]
    # Mọi dòng chưa ánh xạ trong phần HĐKD đều ngăn tuyên bố đủ, kể cả tổng vẫn khớp.
    if not reason:
        # With RDP, read_fact resolves accounting lines by label and retains RDP IDs in evidence.
        matched_codes = {cell['evidence']['row_code'] for cell in lines.values()
                         if cell.get('evidence', {}).get('row_code')}
        end_code = (lines['20'].get('evidence') or {}).get('row_code')
        tables = [t for t in report.get('statements', []) if t['statement_type'] == 'cash_flow_indirect' and t['metadata'].get('applicable')]
        if len(tables) == 1:
            rows = tables[0]['lines']
            is_rdp = tables[0]['metadata'].get('context_status') == 'operator_confirmed_rdp'
            end = next((i for i, row in enumerate(rows) if row['code'] == (end_code if is_rdp else '20')), len(rows))
            for row in rows[:end]:
                code = row['code']
                unknown = (code not in matched_codes and any(str(v).strip() for v in row['cells'])) if is_rdp else (
                    (code and code not in LINES) or (not code and any(str(v).strip() for v in row['cells'])))
                if unknown:
                    issues.append({'code': code, 'label': row['label'], 'reason': 'unmapped_operating_line'})
    complete = not issues
    matched = complete and all(check['status'] in {'matched', 'within_rounding_bound'} for check in [subtotal, reconciliation])
    status = ('unavailable' if reason else 'partial' if not complete else 'mismatch' if not matched
              else 'available' if all(c.get('review_status') == 'approved' for c in lines.values()) else 'preview')
    net_income = (result(reason=reason, unit='VND') if reason else read_fact(report, 'net_income_total', mode, year))
    steps = []
    if matched:
        running = Decimal(0)
        for code, label, cell in [('01', lines['01']['label'], lines['01']), *[(k, v['label'], v) for k, v in groups.items()]]:
            after = running + Decimal(cell['value'])
            steps.append({'code': code, 'label': label, 'value': cell['value'], 'before': format(running, 'f'), 'after': format(after, 'f'), 'role': 'start' if code == '01' else 'change'})
            running = after
        steps.append({'code': '20', 'label': 'CFO báo cáo', 'value': lines['20']['value'], 'before': '0', 'after': lines['20']['value'], 'role': 'total'})
    return {'year': year, 'source_column_role': 'current' if report and year == report['fiscal_year'] else 'comparative',
            'run_id': report['run_id'] if report else None, 'source_sha256': report['sha256'] if report else None,
            'method': method, 'status': status, 'reason': reason, 'complete': complete, 'reconciled': matched,
            'lines': lines, 'groups': groups, 'net_income': net_income, 'calculated_cfo': calculated,
            'subtotal_check': subtotal, 'reconciliation': reconciliation, 'issues': issues, 'steps': steps}


def analyze_cash_flow(reports, mode, years, *, source_run_ids=None):
    """UC3 so cột cùng phiên bản. UC5 dùng đúng bản/cột đang tính số dư từng năm."""
    by_year = {r['fiscal_year']: r for r in reports}
    if source_run_ids is not None:
        by_id = {r['run_id']: r for r in reports}
        by_year = {year: by_id.get(run_id) for year, run_id in source_run_ids.items()}
    periods = []
    with localcontext() as precision:
        precision.prec = 64
        for year in years:
            report = by_year.get(year)
            previous_report = by_year.get(year - 1) if source_run_ids is not None else report
            current, previous = _bridge(report, mode, year), _bridge(previous_report, mode, year - 1)
            contributions = {c: {**_derived({'current': current['lines'][c], 'previous': previous['lines'][c]}, 'current - previous', subtract=True), 'label': LINES[c][0]}
                             for c in OPERANDS}
            delta = _derived({'current': current['lines']['20'], 'previous': previous['lines']['20']}, 'current - previous', subtract=True)
            residual_delta = _derived({'current': current['reconciliation']['residual'], 'previous': previous['reconciliation']['residual']}, 'current - previous', subtract=True)
            explained = _derived({**contributions, 'unreconciled_difference': residual_delta}, 'sum(line_deltas) + residual_delta')
            complete = current['reconciled'] and previous['reconciled']
            periods.append({'year': year, 'current': current, 'previous': previous,
                            'change': {'complete': complete, 'difference': delta, 'contributions': contributions,
                                       'residual_difference': residual_delta, 'explained': explained,
                                       'reconciliation': _check(delta, explained, [])}})
    return {'formula_version': FORMULA_VERSION, 'method': 'indirect_profit_before_tax_to_cfo', 'periods': periods,
            'comparison_basis': 'dividend_cash_inputs' if source_run_ids is not None else 'same_report_comparative',
            'operand_codes': OPERANDS, 'group_labels': GROUPS,
            'limitations': ['Điểm đầu là LNTT; LNST hiển thị bên cạnh và không được cộng với thuế thực nộp để suy LNTT.',
                            'Dấu điều chỉnh giữ nguyên từ BCLCTT; subtotal 08 chỉ đối chiếu, không cộng hai lần.',
                            'Ô trống hoặc dòng chưa ánh xạ không được coi là 0; tổng khớp chưa đủ xác nhận đầy đủ.',
                            ('Mỗi năm dùng đúng bản và cột đã chọn để tính số dư tiền sau chi.' if source_run_ids is not None else
                             'Cột năm trước lấy từ cùng phiên bản, có thể đã trình bày lại; không thay báo cáo độc lập của năm trước.'),
                            'Sai số làm tròn giả định tối đa nửa đơn vị hiển thị mỗi ô; số VND nguyên đối chiếu chính xác.',
                            'Đây là phân rã số học, không tự chứng minh nguyên nhân vận hành hoặc chất lượng lợi nhuận.']}
