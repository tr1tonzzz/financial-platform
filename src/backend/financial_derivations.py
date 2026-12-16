"""Các phép suy ra có nguồn cho UC5; không suy dữ kiện từ ô trống hoặc vốn điều lệ.

Chỉ dùng các ô cùng bản SSC, kỳ, phạm vi và quyết định duyệt. Công thức được
khai báo hữu hạn, không giải ngược EPS để tạo số cổ phiếu rồi tính lại EPS.
PDF phải qua bước đọc và xác minh thành bộ bảng có bằng chứng trước khi dùng.
Số cổ phiếu đăng ký VSDC không thay số cổ phiếu bình quân gia quyền.
"""
from datetime import datetime
from decimal import Decimal, localcontext
import re

from backend.analytics import result
from backend.extraction.normalization import UNIT_MULTIPLIERS
from backend.extraction.parser import norm
from backend.extraction.statements import number, annual_columns


# Mã dòng chỉ áp cho chỉ tiêu chuẩn; chỉ tiêu bổ sung phải khớp tên đầy đủ.
# Không coi các khoản trích quỹ riêng lẻ là tổng mọi điều chỉnh của EPS.
FACTS = {
    'net_income_total': ('LNST hợp nhất', 'income_statement', '60', 'VND', (
        'Lợi nhuận sau thuế thu nhập doanh nghiệp', 'Lợi nhuận sau thuế TNDN', 'Lợi nhuận sau thuế')),
    'net_income_parent': ('LNST thuộc cổ đông công ty mẹ', 'income_statement', '61', 'VND', (
        'Lợi nhuận sau thuế của công ty mẹ', 'Lợi nhuận sau thuế công ty mẹ',
        'Lợi nhuận sau thuế của cổ đông công ty mẹ', 'Cổ đông của công ty mẹ', 'Chủ sở hữu của Công ty')),
    'net_income_noncontrolling': ('LNST thuộc cổ đông không kiểm soát', 'income_statement', '62', 'VND', (
        'Lợi nhuận sau thuế của cổ đông không kiểm soát',
        'Lợi nhuận sau thuế của cổ đông thiểu số', 'Lợi nhuận sau thuế của lợi ích không kiểm soát',
        # Tên trường 62 trong form SSC đang thu, dùng cùng mã 62 và đúng KQKD;
        # giữ nhãn nguyên văn trong evidence, không sửa nội dung nguồn.
        'Lợi nhuận sau thuế công ty mẹ không kiểm soát', 'Cổ đông không kiểm soát')),
    'eps_earnings': ('Lợi nhuận dùng tính EPS cơ bản', 'income_statement', None, 'VND', (
        'Lợi nhuận dùng để tính lãi cơ bản trên cổ phiếu',
        'Lợi nhuận sau thuế dùng để tính lãi cơ bản trên cổ phiếu')),
    'eps_total_deductions': ('Tổng điều chỉnh giảm lợi nhuận dùng tính EPS cơ bản', 'income_statement', None, 'VND', (
        'Tổng các khoản điều chỉnh giảm lợi nhuận sau thuế công ty mẹ để tính lãi cơ bản trên cổ phiếu',
        'Tổng điều chỉnh giảm lợi nhuận dùng để tính lãi cơ bản trên cổ phiếu')),
    'weighted_average_ordinary_shares': ('Cổ phiếu phổ thông bình quân gia quyền dùng tính EPS cơ bản', 'income_statement', None, 'shares', (
        'Số cổ phiếu phổ thông bình quân gia quyền dùng để tính lãi cơ bản trên cổ phiếu',
        'Số lượng cổ phiếu phổ thông bình quân gia quyền dùng để tính lãi cơ bản trên cổ phiếu',
        'Số lượng bình quân gia quyền của cổ phiếu phổ thông đang lưu hành',
        'Số cổ phiếu phổ thông đang lưu hành bình quân gia quyền')),
    'cfo': ('Dòng tiền kinh doanh', 'cash_flow', '20', 'VND', (
        'Lưu chuyển tiền thuần từ hoạt động kinh doanh',)),
    'investing_cash_flow': ('Dòng tiền đầu tư thuần', 'cash_flow', '30', 'VND', (
        'Lưu chuyển tiền thuần từ hoạt động đầu tư',)),
    'financing_cash_flow': ('Dòng tiền tài chính thuần', 'cash_flow', '40', 'VND', (
        'Lưu chuyển tiền thuần từ hoạt động tài chính',)),
    'net_cash_flow': ('Lưu chuyển tiền thuần trong kỳ', 'cash_flow', '50', 'VND', (
        'Lưu chuyển tiền thuần trong kỳ',)),
}
FORMULAS = {
    'net_income_parent': ('net_income_total - net_income_noncontrolling', ('net_income_total', 'net_income_noncontrolling'), 'subtract'),
    'net_income_total': ('net_income_parent + net_income_noncontrolling', ('net_income_parent', 'net_income_noncontrolling'), 'add'),
    'eps_earnings': ('net_income_parent - eps_total_deductions', ('net_income_parent', 'eps_total_deductions'), 'subtract'),
    'calculated_basic_eps': ('eps_earnings / weighted_average_ordinary_shares', ('eps_earnings', 'weighted_average_ordinary_shares'), 'divide'),
    'cfo': ('net_cash_flow - investing_cash_flow - financing_cash_flow', ('net_cash_flow', 'investing_cash_flow', 'financing_cash_flow'), 'subtract'),
}
FILLABLE_REASONS = {'missing_financial_row', 'empty_financial_cell'}


def statement_source_kind(report):
    """PDF chỉ là đầu vào khi đã qua xác minh toàn bộ OCR và lưu bảng có nguồn."""
    source = report.get('source') or {}
    if source.get('context_status') == 'verified_ssc_form':
        return 'ssc_table'
    if (report.get('pipeline') == 'rdp_json_statements_v1' and report.get('dataset_approved') is True
            and source.get('operator_confirmation')):
        return 'ssc_table'
    processing = report.get('processing') or {}
    if (source.get('context_status') == 'verified_pdf_statements'
            and report.get('pipeline') == 'pdf_financial_statements_v1'
            and processing.get('all_pages_processed') is True
            and processing.get('extraction_method') == 'paddle_detection_vietocr'):
        return 'pdf_statement'
    return None


def _label(text):
    text = re.sub(r'^[\s•–-]+', '', text)
    text = re.sub(r'^\s*\d+(?:\.\d+)*[.)]?\s*', '', text)
    text = re.sub(r'^\s*(?:[A-EĐ]|I{1,3}|IV|VI{0,3}|IX|X)[.)-]\s*', '', text, flags=re.I)
    text = re.sub(r'\(\s*\d+\s*=\s*[\d\s+−-]+\)\s*$', '', text)
    return norm(re.sub(r'\s*(?:\(\*\)|\(cổ phiếu\)|\(đồng\))\s*$', '', text, flags=re.I))


def read_fact(report, code, mode, year, *, definition=None):
    """Đọc ô nguồn/correction cùng cổng kỳ, đơn vị và duyệt.

    Định nghĩa bổ sung do nghiệp vụ gọi cung cấp, tránh nhân đôi bộ đọc cho
    UC4. FACTS vẫn là tập đầu vào của UC5, không tự mở rộng payload cũ.
    """
    label, kind, row_code, unit, aliases = definition if definition is not None else FACTS[code]
    source = report.get('source') or {}
    evidence = dict(source_sha256=report['sha256'], source_url=source.get('url'),
                    ticker=report['ticker'], scope=report['scope'], fiscal_year=year)
    for pattern in ['%d/%m/%Y', '%Y-%m-%d']:
        try:
            evidence['report_published_date'] = datetime.strptime(source.get('published_at'), pattern).date().isoformat()
            break
        except (TypeError, ValueError):
            pass
    meta = dict(label=label, unit=unit, run_id=report['run_id'], fiscal_year=year,
                source_kind=statement_source_kind(report), source_fiscal_year=report['fiscal_year'],
                source_column_role='current' if year == report['fiscal_year'] else 'comparative',
                review_revision=(report.get('dataset_review') or {}).get('id'),
                value_origin='reported', evidence=evidence)

    def blocked(reason):
        return result(reason=reason, **meta)

    if mode not in {'approved', 'preview'}:
        raise ValueError('Chế độ phân tích không hợp lệ')
    if statement_source_kind(report) is None:
        return blocked('unsupported_statement_source')
    if report['scope'] != 'consolidated':
        return blocked('incompatible_context')
    if year not in {report['fiscal_year'], report['fiscal_year'] - 1}:
        return blocked('incompatible_period')
    if (report.get('dataset_review') or {}).get('decision') == 'rejected':
        return blocked('rejected')
    if kind == 'cash_flow':
        method = report.get('processing', {}).get('cash_flow_method')
        if method not in {'direct', 'indirect'}:
            return blocked('unresolved_cash_flow_method')
        kind += '_' + method
    note_fact = code in {'eps_earnings', 'eps_total_deductions', 'weighted_average_ordinary_shares'}
    tables = [s for s in report.get('statements', []) if s['statement_type'] == kind
              and s['metadata'].get('applicable') is True]
    if note_fact and statement_source_kind(report) == 'pdf_statement':
        notes = [s for s in report.get('statements', []) if s['statement_type'] == 'eps_note'
                 and s['metadata'].get('applicable') is True
                 and any(r.get('fact_code') == code for r in s['lines'])]
        if notes:
            tables = notes
        if len(tables) > 1 and all(t['statement_type'] == 'eps_note' for t in tables):
            observations = [read_fact({**report, 'statements': [table]}, code, mode, year) for table in tables]
            if all(v['value'] is not None for v in observations) and len({v['value'] for v in observations}) == 1:
                first = observations[0]
                return {**first, 'evidence': {**first['evidence'],
                        'corroborating_locations': [v['evidence'] for v in observations]}}
            return blocked('not_approved' if all(v['reason'] == 'not_approved' for v in observations)
                           else 'ambiguous_financial_row')
    if len(tables) != 1:
        return blocked('missing_or_ambiguous_statement')
    table = tables[0]
    if table.get('review_status') == 'rejected':
        return blocked('rejected')
    aliases = {_label(a) for a in aliases}
    from backend.extraction.pdf_statements import eps_note_fact, pdf_label_match, subtotal_eps_evidence
    is_note = table['statement_type'] == 'eps_note'
    candidates = [r for r in table['lines'] if (r.get('fact_code') == code if is_note
                  else r['code'] == row_code if row_code else _label(r['label']) in aliases)]
    rdp_table = table['metadata'].get('context_status') == 'operator_confirmed_rdp'
    if rdp_table:
        from backend.extraction.rdp import matching_rows
        candidates = matching_rows(table['lines'], aliases, total_equity=code == 'total_equity')
    if not candidates:
        return blocked('missing_financial_row')
    if len(candidates) != 1:
        return blocked('ambiguous_financial_row')
    row = candidates[0]
    definition = ' '.join(e['text'] for e in row.get('pdf_evidence', {}).get('definition_entries', []))
    matched = (_label(row['label']) in aliases or (statement_source_kind(report) == 'pdf_statement'
               and row_code is not None and (any(a in _label(row['label']) for a in aliases)
                   or (row.get('label_match') == 'approximate_requires_review'
                       and any(pdf_label_match(row['label'], a) for a in aliases)))))
    note_matched = (eps_note_fact(row['label'], definition) == code or
                    (code == 'eps_earnings' and row.get('label_origin') == 'eps_subtotal_layout'
                     and subtotal_eps_evidence(row.get('pdf_evidence', {})))) if is_note else False
    if (not note_matched if is_note else not (matched or rdp_table)):
        return blocked('unresolved_line_definition')
    proof = table['metadata'].get('unit_evidence') or {}
    if row.get('unit_kind') == 'per_share':
        return blocked('incompatible_unit')
    multiplier = UNIT_MULTIPLIERS.get(proof.get('unit')) if unit == 'VND' else 1
    if multiplier is None:
        return blocked('incompatible_unit')
    role = meta['source_column_role']
    excluded = [c for c in table['columns'] if c.get('column_role') == role and c.get('period_consistency') == 'different']
    columns = annual_columns(table, role)
    evidence['excluded_columns'] = excluded
    def matches_period(column):
        if column.get('fiscal_year') != year or column.get('basis') != 'annual':
            return False
        if kind == 'balance_sheet':
            return column.get('period_kind') == 'instant' and column.get('as_of_date') == f'{year}-12-31'
        return (column.get('period_kind') == 'duration' and column.get('period_start') == f'{year}-01-01'
                and column.get('period_end') == f'{year}-12-31')

    if not columns or not all(matches_period(column) for column in columns):
        return blocked('inconsistent_statement_period' if excluded else 'incompatible_period')
    approved = report.get('dataset_approved') is True and table.get('review_status') == 'approved'
    meta['review_status'] = 'approved' if approved else 'source_unreviewed'
    cells = row.get('reviewed_cells') if approved else row['cells']
    if cells is None or any(type(c.get('position')) is not int or c['position'] < 0
                            or c['position'] >= len(cells) or c['position'] >= len(row['cells']) for c in columns):
        return blocked('invalid_financial_cell')
    evidence.update(statement_key=table['key'], row_code=row['code'], row_label=row['label'],
                    row_position=row['position'], unit_evidence=proof if unit == 'VND' else {'unit': 'shares', 'method': 'explicit_quantity_label'},
                    columns=[{**c, 'raw_value': row['cells'][c['position']], 'used_value': cells[c['position']]} for c in columns])
    if row.get('pdf_evidence'):
        evidence['pdf_evidence'] = row['pdf_evidence']
        evidence['pdf_page_index'] = row['pdf_evidence']['pdf_page_index']
        evidence['label_match'] = row.get('label_match')
    if mode == 'approved' and not approved:
        return blocked('not_approved')
    values = [number(cells[c['position']]) for c in columns if cells[c['position']].strip()]
    if not values:
        return blocked('inconsistent_statement_period' if excluded else 'empty_financial_cell')
    if any(v is None for v in values):
        return blocked('invalid_financial_cell')
    if len(set(values)) != 1:
        return blocked('conflicting_current_columns')
    with localcontext() as context:
        context.prec = 64
        value = values[0] * multiplier
    if abs(value) >= 10**30 or (unit == 'VND' and value != value.to_integral_value()):
        return blocked('invalid_normalized_monetary_value')
    if code == 'eps_total_deductions' and value < 0:
        return blocked('unexpected_eps_deductions_sign')
    return result(value, status='available' if approved else 'preview', **meta)


def calculate(code, inputs):
    """Giữ cây đầu vào và lý do thiếu; phép chia chỉ chấp nhận mẫu số dương."""
    formula, operands, operation = FORMULAS[code]
    selected = {key: inputs[key] for key in operands}
    missing = [key for key, cell in selected.items() if cell['value'] is None]
    conflicts = [key for key, cell in selected.items() if (cell.get('reconciliation') or {}).get('status') == 'different']
    meta = dict(label='EPS cơ bản tự tính' if code == 'calculated_basic_eps' else FACTS[code][0],
                unit='VND/share' if code == 'calculated_basic_eps' else 'VND', value_origin='calculated',
                formula=formula, operands=list(operands), inputs=selected, missing_inputs=missing,
                conflicting_inputs=conflicts,
                review_status='approved' if all(c.get('review_status') == 'approved' for c in selected.values()) else 'source_unreviewed')
    if missing or conflicts:
        return result(reason='conflicting_calculation_inputs' if conflicts else 'missing_calculation_inputs', **meta)
    values = [Decimal(c['value']) for c in selected.values()]
    if operation == 'divide' and values[1] <= 0:
        return result(reason='nonpositive_denominator', **meta)
    with localcontext() as context:
        context.prec = 64
        value = (sum(values) if operation == 'add' else values[0] - sum(values[1:]) if operation == 'subtract'
                 else values[0] / values[1])
    return result(value, status='available' if meta['review_status'] == 'approved' else 'preview', **meta)


def reconcile(reported, calculated, *, per_share=False):
    if reported['value'] is None or calculated['value'] is None:
        return {'status': 'unavailable', 'difference': None}
    with localcontext() as context:
        context.prec = 64
        difference = Decimal(calculated['value']) - Decimal(reported['value'])
        status = 'matched' if difference == 0 else 'different'
        if per_share and difference:
            # Chỉ phân biệt sai khác vượt độ chính xác của ô công bố. Không
            # làm tròn đầu vào/kết quả tính hoặc khẳng định nguyên nhân hồi tố.
            raw = [number(c['used_value']) for c in (reported.get('evidence') or {}).get('columns', [])
                   if c.get('used_value', '').strip()]
            if raw and all(v is not None for v in raw):
                quantum = min(Decimal(10) ** min(0, v.as_tuple().exponent) for v in raw)
                if abs(difference) <= quantum / 2:
                    status = 'within_source_precision'
    return {'status': status, 'difference': format(difference, 'f')}


def supplement(reported, calculated):
    """Không thay số đã công bố; không dùng công thức để vượt lỗi/duyệt nguồn."""
    reconciliation = reconcile(reported, calculated)
    if reported['value'] is None and reported.get('reason') in FILLABLE_REASONS and calculated['value'] is not None:
        return {**reported, **calculated, 'reported': reported, 'reconciliation': reconciliation}
    return {**reported, 'calculation': calculated, 'reconciliation': reconciliation}


def financial_inputs(report, mode, *, year=None):
    """Giải hữu hạn theo thứ tự; hai đẳng thức lợi nhuận chỉ dùng đầu vào gốc.

    Không cho một chỉ tiêu đi vòng qua chính nó. Các kết quả trung gian giữ
    số âm hợp lệ, không dùng abs() để che lỗ hoặc dấu của dòng tiền.
    """
    year = report['fiscal_year'] if year is None else year
    direct = {code: read_fact(report, code, mode, year) for code in FACTS}
    output = dict(direct)
    for code in ['net_income_parent', 'net_income_total']:
        output[code] = supplement(direct[code], calculate(code, direct))
    for code in ['eps_earnings', 'cfo']:
        output[code] = supplement(direct[code], calculate(code, output))
    output['calculated_basic_eps'] = calculate('calculated_basic_eps', output)
    return output
