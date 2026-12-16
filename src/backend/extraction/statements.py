"""Ánh xạ bộ bảng có cấu trúc sang sáu ứng viên; không áp đơn vị tiền cho mọi dòng."""
from copy import deepcopy
from decimal import Decimal, localcontext
import re

from .normalization import UNIT_MULTIPLIERS, monetary_unit
from .parser import RULES, norm

BALANCE_RELATIONS = {
    'assets_equal_funding': ('270', '300', '400'),
    'equity_subtotal': ('400', '410', '430'),
}

def number(raw):
    """SSC dùng dấu phẩy phân nhóm và dấu chấm thập phân; không làm tròn số nguồn."""
    raw = raw.strip()
    if not re.fullmatch(r'(?:-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?|'
                        r'\((?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?\))', raw):
        return None
    value = Decimal(raw.strip('()').replace(',', ''))
    return -value if raw.startswith('(') else value


# Lấy đơn vị khai báo trên SSC và từ chối các khai báo mâu thuẫn trước khi chuẩn hóa.
def unit_from_fields(fields):
    hits = set()
    evidence = []
    for field in fields:
        if 'donvi' not in norm(field['label']) or 'tinh' not in norm(field['label']):
            continue
        unit = monetary_unit('Đơn vị tính: ' + field['value'])
        if unit:
            hits.add(unit)
            evidence.append(field)
    if len(hits) > 1:
        raise ValueError('SSC khai báo nhiều đơn vị tiền mâu thuẫn')
    return {'unit': next(iter(hits)), 'method': 'ssc_declared_unit', 'fields': evidence} if hits else None


# Tìm dòng theo mã và tên trong đúng loại bảng, dùng phương pháp lưu chuyển để chọn bảng CFO.
def core_matches(tables, cash_flow_method, label_matcher=None):
    result = {}
    for metric, (kind, code, aliases) in RULES.items():
        kind = ('cash_flow_' + cash_flow_method) if metric == 'cfo' and cash_flow_method else kind
        matches = [(key, row) for key, table in tables.items() if table['statement_type'] == kind
                   for row in table['rows'] if row['code'] == code
                   and any((label_matcher(row['label'], alias) if label_matcher else norm(alias) in norm(row['label'])) for alias in aliases)]
        result[metric] = matches
    return result


# Gắn vai trò hiện tại/so sánh và ngữ cảnh ngày/kỳ cho cột, giữ chưa rõ khi nhãn không được nhận diện.
def column_context(headers, kind, year):
    if len(headers) < 4:
        raise ValueError('Số cột bảng SSC không được hỗ trợ')
    values = headers[3:]
    result = []
    for index, label in enumerate(values):
        text = norm(label)
        instant = kind == 'balance_sheet'
        if instant:
            role = 'current' if text == norm('Số cuối kỳ') else 'comparative' if text == norm('Số đầu kỳ') else None
        else:
            role = 'comparative' if 'namtruoc' in text else 'current' if 'namnay' in text else None
        fiscal_year = year if role == 'current' else year-1 if role == 'comparative' else None
        result.append({'position': index, 'label': label, 'column_role': role,
                       'fiscal_year': fiscal_year, 'period_kind': 'instant' if instant else 'duration',
                       'as_of_date': f'{fiscal_year}-12-31' if instant and fiscal_year else None,
                       'period_start': f'{fiscal_year}-01-01' if not instant and fiscal_year else None,
                       'period_end': f'{fiscal_year}-12-31' if not instant and fiscal_year else None,
                       'basis': 'annual' if fiscal_year else 'unknown',
                       'restatement_status': 'unknown'})
    return result


def annual_period_checks(statements, method, *, reviewed=False):
    """Đối chiếu LNTT KQKD với điểm xuất phát của LCTT gián tiếp cùng kỳ.

    Form SSC năm có thể chứa số một quý ở cột «Kỳ này» và số năm ở bảng
    khác. Không suy ngày quý từ độ lớn số tiền. Chỉ đánh dấu cột mâu thuẫn;
    cột lũy kế khớp vẫn dùng được. Thiếu dòng đối chiếu không tự thành lỗi.
    """
    checks = []
    if method != 'indirect':
        return checks
    income = [s for s in statements if s['statement_type'] == 'income_statement' and s['metadata'].get('applicable') is True]
    cash = [s for s in statements if s['statement_type'] == 'cash_flow_indirect' and s['metadata'].get('applicable') is True]
    if len(income) != 1 or len(cash) != 1:
        return checks
    income, cash = income[0], cash[0]
    def row(table, code, aliases):
        if table['metadata'].get('context_status') == 'operator_confirmed_rdp':
            from .rdp import matching_rows
            matches = matching_rows(table['lines'], aliases)
            return matches[0] if len(matches) == 1 else None
        matches = [r for r in table['lines'] if r['code'] == code
                   and any(norm(a) in norm(r['label']) for a in aliases)]
        return matches[0] if len(matches) == 1 else None
    top = row(income, '50', ['Tổng lợi nhuận kế toán trước thuế', 'Lợi nhuận kế toán trước thuế'])
    base = row(cash, '01', ['Lợi nhuận trước thuế'])
    if top is None or base is None:
        return checks
    top_cells = top.get('reviewed_cells', top['cells']) if reviewed else top['cells']
    base_cells = base.get('reviewed_cells', base['cells']) if reviewed else base['cells']
    units = [UNIT_MULTIPLIERS.get((t['metadata'].get('unit_evidence') or {}).get('unit')) for t in [income, cash]]
    if any(u is None for u in units):
        return checks
    for column in income['columns']:
        position = column.get('position')
        if column.get('column_role') not in {'current', 'comparative'} or type(position) is not int or not 0 <= position < len(top_cells):
            continue
        value = number(top_cells[position])
        annual = [c for c in cash['columns'] if c.get('fiscal_year') == column.get('fiscal_year')
                  and c.get('column_role') == column.get('column_role') and c.get('basis') == 'annual'
                  and c.get('period_start') == column.get('period_start') and c.get('period_end') == column.get('period_end')
                  and type(c.get('position')) is int and 0 <= c['position'] < len(base_cells)
                  and base_cells[c['position']].strip()]
        amounts = [number(base_cells[c['position']]) for c in annual]
        if value is None or not amounts or any(v is None for v in amounts) or len(set(amounts)) != 1:
            continue
        with localcontext() as context:
            context.prec = 64
            delta = value * units[0] - amounts[0] * units[1]
        checks.append({'check': 'income_cashflow_profit_before_tax', 'status': 'matched' if delta == 0 else 'different',
                       'fiscal_year': column['fiscal_year'], 'column_role': column['column_role'],
                       'statement_key': income['key'], 'column_position': position,
                       'difference_vnd': str(delta),
                       'income': {'statement_key': income['key'], 'row_code': top['code'], 'row_position': top['position'],
                                  'column_position': position, 'raw_value': top['cells'][position], 'used_value': top_cells[position]},
                       'cash_flow': {'statement_key': cash['key'], 'row_code': base['code'], 'row_position': base['position'],
                                     'columns': [{**c, 'raw_value': base['cells'][c['position']], 'used_value': base_cells[c['position']]} for c in annual]}})
    return checks


def validate_statement_periods(statements, method, *, reviewed=False):
    """Trả bản đọc có kiểm tra kỳ, giữ nguyên dữ liệu/metadata đã lưu và mọi ô nguồn."""
    output = deepcopy(statements)
    checks = annual_period_checks(output, method, reviewed=reviewed)
    for table in output:
        by_column = {c['column_position']: c for c in checks if c['statement_key'] == table['key']}
        for column in table['columns']:
            column.pop('period_consistency', None)
            if column['position'] in by_column:
                column['period_consistency'] = by_column[column['position']]['status']
        table['metadata']['period_checks'] = list(by_column.values())
    return output, checks


def annual_columns(table, role):
    """Không gọi một cột số quý là số năm khi đã có bằng chứng mâu thuẫn kỳ."""
    return [c for c in table['columns'] if c.get('column_role') == role and c.get('period_consistency') != 'different']


def metric_period_issue(metric, checks):
    """Kiểm cả ứng viên cũ đã duyệt bằng chứng ô, không sửa lịch sử duyệt."""
    proof = (metric.get('evidence') or {}).get('evidence') or {}
    positions = {c['position'] for c in proof.get('columns', [])}
    return any(c['status'] == 'different' and c['statement_key'] == proof.get('statement_key')
               and c['column_position'] in positions for c in checks)


def line_unit_kind(label):
    """Tên có chữ EPS không đồng nghĩa đơn vị đồng/cổ phiếu.

    Lợi nhuận dùng tính EPS là tổng tiền; số cổ phiếu bình quân là số lượng.
    Chỉ dòng lãi/lỗ trên cổ phiếu mới mang đơn vị trên mỗi cổ phiếu.
    """
    text = norm(re.sub(r'^\s*\d+(?:\.\d+)*[.)]?\s*', '', label))
    if text.startswith(('socophieu', 'soluong', 'binhquangiaquyen')) and 'cophieu' in text:
        return 'shares'
    if (re.match(r'^(?:lai|lo|lailo|lolai)(?:coban|suygiam)tren(?:mot|moi)?cophieu', text)
            or text in {'eps', 'epscoban', 'epssuygiam'}):
        return 'per_share'
    return 'unspecified'


# Giữ nguyên bộ dòng/cột nguồn rồi tạo sáu ứng viên VND với ngữ cảnh kỳ và bằng chứng ô tương ứng.
def parse_statements(payload, default_monetary_unit='VND', *, statement_units=None, label_matcher=None):
    year = payload['fiscal_year']
    method = payload['context']['cash_flow_method']
    if default_monetary_unit != 'VND':
        raise ValueError('Quy ước đơn vị mặc định của SSC phải là VND')
    declared = unit_from_fields(payload['context']['fields'])
    # VND là quy ước nguồn do cấu hình chọn, không phải đơn vị đã đọc từ PDF.
    # Khai báo trực tiếp của SSC được ưu tiên; không áp hệ số tiền cho EPS.
    proof = declared or {'unit': default_monetary_unit, 'method': 'ssc_source_convention'}
    unit_evidence = {key: (statement_units or {}).get(key, proof) for key in payload['tables']}
    if any(p.get('unit') not in UNIT_MULTIPLIERS for p in unit_evidence.values()):
        raise ValueError('Đơn vị bảng không được hỗ trợ')
    statements = []
    for key, table in payload['tables'].items():
        selected = not key.startswith('LCTT-') or key == ('LCTT-GT' if method == 'indirect' else 'LCTT-TT' if method == 'direct' else None)
        columns = column_context(table['headers'], table['statement_type'], year)
        lines = []
        for position, row in enumerate(table['rows']):
            if row['position'] != position or len(row['cells']) != len(columns):
                raise ValueError('Bộ dòng/cột nguồn SSC bị thiếu hoặc sai thứ tự')
            lines.append({**row, 'numeric_values': [None if number(s) is None else str(number(s)) for s in row['cells']],
                          'unit_kind': line_unit_kind(row['label']),
                          'validation_status': 'source_unreviewed'})
        statements.append({'key': key, 'statement_type': table['statement_type'], 'headers': table['headers'],
                           'columns': columns, 'lines': lines,
                           'metadata': {'applicable': selected if method or not key.startswith('LCTT-') else None,
                                        'unit_evidence': unit_evidence.get(key), 'cash_flow_method': method,
                                        'validation_status': 'source_unreviewed'}})
    statements, period_checks = validate_statement_periods(statements, method)
    matches = core_matches(payload['tables'], method, label_matcher)
    rows = []
    for metric, locations in matches.items():
        reason, value, evidence = None, None, None
        if len(locations) != 1:
            reason = 'missing_or_ambiguous_row'
        else:
            key, row = locations[0]
            proof = unit_evidence.get(key)
            statement = next(s for s in statements if s['key'] == key)
            columns = statement['columns']
            # Hai bộ cột kỳ/lũy kế có thể trống; không chỉ lấy cột số đầu tiên có giá trị.
            current = [(c, number(row['cells'][c['position']])) for c in annual_columns(statement, 'current')
                       if row['cells'][c['position']].strip()]
            values = {v for _, v in current if v is not None}
            if not payload['context'].get('verified'):
                reason = 'unverified_report_context'
            elif not current or any(v is None for _, v in current):
                reason = ('inconsistent_statement_period' if any(c.get('period_consistency') == 'different'
                          and c.get('column_role') == 'current' for c in columns) else 'missing_or_invalid_current_value')
            elif len(values) != 1:
                reason = 'conflicting_current_columns'
            else:
                with localcontext() as precision:
                    precision.prec = 64
                    amount = current[0][1] * UNIT_MULTIPLIERS[proof['unit']]
                if amount != amount.to_integral_value() or len(str(abs(int(amount)))) > 30:
                    reason = 'invalid_normalized_monetary_value'
                else:
                    value = str(int(amount))
            evidence = {'statement_key': key, 'statement_type': payload['tables'][key]['statement_type'],
                        'row_position': row['position'], 'row_code': row['code'], 'row_label': row['label'],
                        'raw_value': row['cells'][current[0][0]['position']] if current else None,
                        'columns': [c for c, _ in current], 'raw_unit': proof['unit'],
                        'unit_evidence': proof, 'extraction_method': 'ssc_html_table'}
        instant = metric not in ['net_income_total', 'cfo']
        rows.append({'metric_code': metric, 'ticker': payload['ticker'], 'fiscal_year': year,
                     'scope': payload['scope'], 'value_vnd': value, 'unit': 'VND',
                     'status': 'pending_review' if value is not None else 'missing_or_ambiguous', 'reason': reason,
                     'period_kind': 'instant' if instant else 'duration',
                     'period_start': None if instant else f'{year}-01-01',
                     'period_end': None if instant else f'{year}-12-31',
                     'as_of_date': f'{year}-12-31' if instant else None, 'evidence': evidence})
    summary = {'context': payload['context'], 'present_count': sum(r['value_vnd'] is not None for r in rows),
               'cash_flow_method': method, 'statement_counts': {s['key']: len(s['lines']) for s in statements},
               'validation_status': 'pending_review', 'balance_checks': balance_checks(payload['tables'].get('BCDKT')),
               'period_checks': period_checks}
    return rows, statements, summary


# Kiểm quan hệ tổng cộng trên mọi cột nguồn, không gắn số cột với một doanh nghiệp.
def balance_checks(table):
    checks = []
    if not table:
        return checks
    for column in range(len(table['headers'])-3):
        for name, codes in BALANCE_RELATIONS.items():
            matches = [[number(r['cells'][column]) for r in table['rows'] if r['code'] == code] for code in codes]
            valid = all(len(values) == 1 and values[0] is not None for values in matches)
            difference = matches[0][0] - sum(v[0] for v in matches[1:]) if valid else None
            checks.append({'check': name, 'column': column, 'difference_raw': str(difference) if difference is not None else None,
                           'status': 'pass' if difference == 0 else 'fail' if valid else 'missing'})
    return checks
