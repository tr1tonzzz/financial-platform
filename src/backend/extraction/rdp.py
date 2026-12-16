"""Preserve RDP's row identifiers and annual values; do not invent DN line codes."""
from decimal import Decimal, localcontext
import re
from .parser import RULES, norm
from .statements import line_unit_kind, number


def label_key(label):
    label = re.sub(r'^\s*(?:[IVXLCDM]+|[A-Z]|\d+)[.\-–:]\s*', '', label)
    return norm(re.split(r'[({]', label, maxsplit=1)[0])


def matching_rows(lines, aliases, *, total_equity=False):
    labels = {label_key(a) for a in aliases}
    matches = [row for row in lines if label_key(row['label']) in labels]
    if total_equity and len(matches) == 2:
        section = [r for r in matches if re.match(r'^D\s*[.:-]', r['label'].strip()) and r.get('source_row_type') == 'F']
        subtotal = [r for r in matches if re.match(r'^I\s*[.:-]', r['label'].strip()) and r.get('source_row_type') == 'F']
        if len(section) == len(subtotal) == 1:
            return section
    return matches


def review_cash_flow_method(tables):
    # RDP can return an empty template for the other cash flow method.
    methods = [t['statement_type'].removeprefix('cash_flow_') for t in tables
               if t['statement_type'] in {'cash_flow_direct', 'cash_flow_indirect'}
               and any(any(row['cells']) for row in t['lines'])]
    if len(methods) != 1:
        raise ValueError('Cần đúng một bảng lưu chuyển tiền tệ có số để xác định phương pháp lập.')
    return methods[0]


def reviewed_context(tables, method):
    """Apply the operator's calendar-year attestation to observed columns only."""
    for table in tables:
        kind = table['statement_type']
        table['metadata'].update(applicable=kind in {'balance_sheet', 'income_statement', f'cash_flow_{method}'},
                                 context_status='operator_confirmed_rdp', cash_flow_method=method)
        for column in table['columns']:
            year = column['fiscal_year']
            if kind == 'balance_sheet':
                column['as_of_date'] = f'{year}-12-31'
            else:
                column.update(period_start=f'{year}-01-01', period_end=f'{year}-12-31')
    return tables


def confirmed_candidate_period(evidence, tables, year):
    """Use the operator-confirmed period of the exact table cell in the candidate proof."""
    proof = evidence.get('evidence') or {}
    table = next((t for t in tables if t['key'] == proof.get('statement_key')
                  and t['metadata'].get('applicable') is True), None)
    if not table or len(proof.get('columns', [])) != 1:
        return evidence
    column = next((c for c in table['columns'] if c['position'] == proof['columns'][0]['position']
                   and c['fiscal_year'] == year and c['column_role'] == 'current'), None)
    row = next((r for r in table['lines'] if r['position'] == proof.get('row_position')
                and r['code'] == proof.get('row_code')), None)
    if column is None or row is None:
        return evidence
    position = column['position']
    return {**evidence, **{key: column.get(key) for key in ('period_kind', 'as_of_date', 'period_start', 'period_end')},
            'evidence': {**proof, 'columns': [{**column, 'raw_value': row['cells'][position],
                                             'used_value': row['reviewed_cells'][position]}]}}


def check_reviewed_balance(tables):
    # RDP row IDs differ from the accounting form's printed codes.
    groups = [
        ('Tổng cộng tài sản', 'Nợ phải trả', 'Vốn chủ sở hữu'),
        ('Tổng cộng tài sản', 'Tài sản ngắn hạn', 'Tài sản dài hạn'),
    ]
    for table in tables:
        if table['statement_type'] != 'balance_sheet':
            continue
        for labels in groups:
            rows = [matching_rows(table['lines'], (label,), total_equity=label == 'Vốn chủ sở hữu')
                    for label in labels]
            if any(len(matches) != 1 for matches in rows):
                continue
            for col in table['columns']:
                values = [number(matches[0]['reviewed_cells'][col['position']]) for matches in rows]
                if None not in values:
                    with localcontext() as context:
                        context.prec = 64
                        valid = values[0] == values[1] + values[2]
                    if not valid:
                        raise ValueError('Bảng cân đối RDP còn chênh lệch phép cộng. Hãy đối chiếu và sửa ô trước khi duyệt.')


def parse_tables(payload):
    year = payload['fiscal_year']
    statements = []
    for key, table in payload['tables'].items():
        periods = table['periods']
        columns = []
        instant = table['statement_type'] == 'balance_sheet'
        for i, period in enumerate(periods):
            if not re.fullmatch(r'20\d{2}', period):
                raise ValueError('Kỳ RDP không phải năm tài chính được hỗ trợ')
            fy = int(period)
            columns.append({'position': i, 'label': period, 'fiscal_year': fy,
                'column_role': 'current' if fy == year else 'comparative' if fy == year-1 else 'historical',
                'period_kind': 'instant' if instant else 'duration',
                'as_of_date': None, 'period_start': None, 'period_end': None, 'basis': 'annual', 'restatement_status': 'unknown'})
        lines = []
        for i, row in enumerate(table['rows']):
            values = [None if row['values'][p] is None else format(Decimal(str(row['values'][p])), 'f') for p in periods]
            lines.append({'position': i, 'code': row['rowCd'], 'label': row['rowNameVi'], 'note': '',
                'cells': ['' if v is None else v for v in values], 'numeric_values': values,
                'unit_kind': line_unit_kind(row['rowNameVi']), 'validation_status': 'source_unreviewed',
                'source_row_type': row.get('rowTypeCd')})
        # Empty templates are not fabricated into statement rows.
        if lines:
            statements.append({'key': key, 'statement_type': table['statement_type'],
                'headers': ['Chỉ tiêu', 'Mã dòng RDP', 'Thuyết minh', *periods], 'columns': columns, 'lines': lines,
                'metadata': {'applicable': None, 'validation_status': 'source_unreviewed',
                    'context_status': 'unverified_table_filing_link', 'cash_flow_method': None,
                    'unit_evidence': {'unit': 'VND', 'method': 'rdp_public_financial_table'}}})
    candidates = []
    for metric, (kind, _, aliases) in RULES.items():
        if metric == 'net_income_total':
            aliases = (*aliases, 'Lợi nhuận sau thuế thu nhập doanh nghiệp')
        matches = []
        for table in statements:
            if not (table['statement_type'] == kind or metric == 'cfo' and table['statement_type'].startswith('cash_flow_')):
                continue
            for row in matching_rows(table['lines'], aliases, total_equity=metric == 'total_equity'):
                for col in table['columns']:
                    value = row['numeric_values'][col['position']]
                    if col['fiscal_year'] == year and value is not None:
                        matches.append((table, row, col, value))
        value, evidence = None, None
        reason = 'missing_or_ambiguous_rdp_row'
        if len(matches) == 1:
            table, row, col, raw = matches[0]
            amount = Decimal(raw)
            evidence = {'statement_key': table['key'], 'statement_type': table['statement_type'],
                'row_position': row['position'], 'row_code': row['code'], 'row_label': row['label'],
                'raw_value': raw, 'columns': [col], 'raw_unit': 'VND',
                'extraction_method': 'rdp_json_table', 'context_status': 'unverified_table_filing_link'}
            if amount != amount.to_integral_value():
                reason = 'rdp_fractional_vnd'
            elif abs(amount) >= Decimal('1e30'):
                reason = 'rdp_value_out_of_range'
            else:
                value = str(int(amount))
                reason = 'rdp_table_filing_link_unverified'
        instant = metric not in ('cfo', 'net_income_total')
        candidates.append({'metric_code': metric, 'ticker': payload['ticker'], 'fiscal_year': year,
            'scope': payload['scope'], 'value_vnd': value, 'unit': 'VND',
            'status': 'pending_review' if value is not None else 'missing_or_ambiguous',
            'reason': reason,
            'period_kind': 'instant' if instant else 'duration', 'period_start': None,
            'period_end': None, 'as_of_date': None,
            'evidence': evidence})
    return candidates, statements, {'context': payload['context'], 'cash_flow_method': None,
        'present_count': sum(r['value_vnd'] is not None for r in candidates),
        'statement_counts': {s['key']: len(s['lines']) for s in statements},
        'validation_status': 'blocked_source_context', 'balance_checks': [], 'period_checks': []}
