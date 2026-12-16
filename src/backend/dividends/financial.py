"""Đọc EPS và các khoản chi từ đúng bảng, kỳ, đơn vị và quyết định duyệt."""
from datetime import datetime
import re

from backend.analytics import result
from backend.extraction.normalization import UNIT_MULTIPLIERS
from backend.extraction.parser import norm
from backend.extraction.rdp import matching_rows
from backend.extraction.statements import number as source_number, annual_columns
from backend.financial_derivations import financial_inputs, reconcile, statement_source_kind
from backend.metrics import OUTFLOWS


def outflow(report, code, mode, *, year=None):
    """Đọc đúng kỳ hiện tại/so sánh; giữ nguồn báo cáo thực sự chứa ô."""
    year = report['fiscal_year'] if year is None else year
    role = 'current' if year == report['fiscal_year'] else 'comparative'
    rule = OUTFLOWS[code]
    metadata = dict(label=rule['label'], unit='VND', definition=rule['definition'],
                    distribution_kind='owner_distribution_grouped' if code == 'distribution' else None,
                    recipient_scope='owners_in_consolidated_cash_flow' if code == 'distribution' else None,
                    review_revision=(report.get('dataset_review') or {}).get('id'), evidence=None,
                    source_fiscal_year=report['fiscal_year'], source_column_role=role, run_id=report['run_id'])

    def blocked(reason):
        return result(reason=reason, **metadata)

    if statement_source_kind(report) is None:
        return blocked('unsupported_statement_source')
    if year not in {report['fiscal_year'], report['fiscal_year']-1}:
        return blocked('incompatible_period')
    # Cả hai layout có cùng dòng 21/36, nhưng chỉ dùng phương pháp được xác minh của báo cáo.
    method = report.get('processing', {}).get('cash_flow_method')
    if method not in {'direct', 'indirect'}:
        return blocked('unresolved_cash_flow_method')
    tables = [s for s in report.get('statements', [])
              if s['statement_type'] == f'cash_flow_{method}' and s['metadata'].get('applicable') is True]
    if len(tables) != 1:
        return blocked('missing_or_ambiguous_statement')
    table = tables[0]
    aliases = {norm(label) for label in rule['aliases']}
    is_rdp = table['metadata'].get('context_status') == 'operator_confirmed_rdp'
    rows = (matching_rows(table['lines'], rule['aliases']) if is_rdp
            else [line for line in table['lines'] if line['code'] == rule['code']])
    if len(rows) != 1:
        return blocked('missing_or_ambiguous_row')
    row = rows[0]
    label = re.sub(r'^\s*\d+[.)]\s*', '', row['label'])
    matched = is_rdp or norm(label) in aliases or (statement_source_kind(report) == 'pdf_statement'
              and any(norm(a) in norm(label) for a in rule['pdf_aliases']))
    if not matched or row.get('unit_kind') == 'per_share':
        return blocked('unresolved_line_definition')
    proof = table['metadata'].get('unit_evidence') or {}
    multiplier = UNIT_MULTIPLIERS.get(proof.get('unit'))
    metadata['evidence'] = {'statement_key': table['key'], 'row_position': row['position'],
                            'row_code': row['code'], 'row_label': row['label'], 'unit_evidence': proof,
                            'source_sha256': report['sha256'], 'columns': []}
    if multiplier is None:
        return blocked('incompatible_unit')
    current = annual_columns(table, role)
    if not current or any(c.get('fiscal_year') != year or c.get('period_kind') != 'duration'
                          or c.get('period_start') != f'{year}-01-01' or c.get('period_end') != f'{year}-12-31'
                          or c.get('basis') != 'annual' for c in current):
        return blocked('incompatible_period')
    if (report.get('dataset_review') or {}).get('decision') == 'rejected':
        return blocked('rejected')
    approved = report.get('dataset_approved') is True and table.get('review_status') == 'approved'
    metadata['review_status'] = 'approved' if approved else 'source_unreviewed'
    cells = row.get('reviewed_cells') if approved else row['cells']
    if cells is None or any(not isinstance(c.get('position'), int) or c['position'] < 0 or c['position'] >= len(cells) for c in current):
        return blocked('missing_or_invalid_current_value')
    metadata['evidence']['columns'] = [{**c, 'raw_value': row['cells'][c['position']],
                                       'used_value': cells[c['position']]} for c in current]
    if mode == 'approved' and not approved:
        return blocked('not_approved')
    # Các form SSC có thể có hai cặp kỳ/lũy kế; bỏ ô rỗng, nhưng không bỏ một ô có chữ sai định dạng.
    values = [source_number(cells[c['position']]) for c in current if cells[c['position']].strip()]
    if not values or any(v is None for v in values):
        return blocked('missing_or_invalid_current_value')
    if len(set(values)) != 1:
        return blocked('conflicting_current_columns')
    signed = values[0] * multiplier
    if signed != signed.to_integral_value() or abs(signed) >= 10**30:
        return blocked('invalid_normalized_monetary_value')
    if signed > 0:
        return blocked('unexpected_outflow_sign')
    # Chỉ đổi dấu sau khi đã xác minh dòng chi; abs() sẽ che một dòng tiền thu/sai dấu.
    return result((-signed).to_integral_value(), **metadata)

def reported_basic_eps(report, mode, *, year=None):
    """Đọc EPS từ bảng đã xác minh, giữ nguồn PDF/SSC, kỳ và cổng duyệt riêng.

    Số vốn góp (411/411a) không thay cho số cổ phiếu bình quân. PDF chỉ được
    dùng sau khi toàn bộ OCR và bộ bảng đã được kiểm tra, lưu và đọc lại.
    """
    year = report['fiscal_year'] if year is None else year
    meta = dict(unit='VND/share', run_id=report['run_id'], fiscal_year=year, source_kind=statement_source_kind(report),
                source_fiscal_year=report['fiscal_year'],
                source_column_role='current' if year == report['fiscal_year'] else 'comparative',
                review_revision=(report.get('dataset_review') or {}).get('id'),
                share_basis={'status': 'unsupported', 'reason': 'unsupported_eps_basis_ssc',
                             'required': ['weighted_average_ordinary_shares', 'eps_share_adjustments']},
                evidence={'source_sha256': report['sha256'], 'source_url': report.get('source', {}).get('url'),
                          'ticker': report['ticker'], 'scope': report['scope'], 'fiscal_year': year})

    def blocked(reason):
        return result(reason=reason, **meta)

    if statement_source_kind(report) is None:
        meta['share_basis'] = {'status': 'unknown', 'reason': 'unsupported_statement_source'}
        return blocked('unsupported_statement_source')
    meta['evidence']['restatement_disclosures'] = [
        t['metadata']['comparative_restatement'] for t in report.get('statements', [])
        if t['statement_type'] == 'eps_note' and (t.get('metadata') or {}).get('comparative_restatement')
        and t['metadata']['comparative_restatement']['fiscal_year'] == year]
    meta['share_basis']['note_policies'] = [
        {**t['metadata']['share_adjustment_policy'], 'review_status':
         'approved' if report.get('dataset_approved') and t.get('review_status') == 'approved' else 'pending_review'}
        for t in report.get('statements', [])
        if t['statement_type'] == 'eps_note' and (t.get('metadata') or {}).get('share_adjustment_policy')]
    # Ngày công bố là dữ liệu nguồn SSC; không dùng ngày hệ thống đang chạy
    # để hợp thức hóa một BCTC chưa tồn tại tại ngày chốt bộ nguồn cổ tức.
    published = report.get('source', {}).get('published_at')
    for pattern in ['%d/%m/%Y', '%Y-%m-%d']:
        try:
            meta['evidence']['report_published_date'] = datetime.strptime(published, pattern).date().isoformat()
            break
        except (ValueError, TypeError):
            pass
    if report['scope'] != 'consolidated':
        return blocked('incompatible_context')
    matches = [(s, line) for s in report.get('statements', []) if s['statement_type'] == 'income_statement'
               and s['metadata'].get('applicable') is True
               for line in (matching_rows(s['lines'], ('Lãi cơ bản trên cổ phiếu',))
                            if s['metadata'].get('context_status') == 'operator_confirmed_rdp'
                            else [r for r in s['lines'] if r['code'] == '70' and 'laicobantrencophieu' in norm(r['label'])])]
    if not matches:
        return blocked('missing_basic_eps')
    if len(matches) != 1:
        return blocked('ambiguous_basic_eps')
    table, line = matches[0]
    meta['evidence'].update(statement_key=table['key'], row_code=line['code'], row_label=line['label'],
                            row_position=line['position'], unit_evidence=table['metadata'].get('unit_evidence'))
    if line.get('pdf_evidence'):
        meta['evidence'].update(pdf_evidence=line['pdf_evidence'], pdf_page_index=line['pdf_evidence']['pdf_page_index'])
    if line.get('unit_kind') != 'per_share':
        return blocked('eps_unit_not_confirmed')
    role = 'current' if year == report['fiscal_year'] else 'comparative'
    if year not in {report['fiscal_year'], report['fiscal_year'] - 1}:
        return blocked('incompatible_period')
    excluded = [c for c in table['columns'] if c.get('column_role') == role and c.get('period_consistency') == 'different']
    columns = annual_columns(table, role)
    meta['evidence']['excluded_columns'] = excluded
    if not columns or any(c.get('fiscal_year') != year or c.get('basis') != 'annual'
                          or c.get('period_kind') != 'duration'
                          or c.get('period_start') != f'{year}-01-01'
                          or c.get('period_end') != f'{year}-12-31' for c in columns):
        return blocked('inconsistent_statement_period' if excluded else 'incompatible_period')
    approved = report.get('dataset_approved') is True and table.get('review_status') == 'approved'
    meta['review_status'] = 'approved' if approved else 'source_unreviewed'
    if (report.get('dataset_review') or {}).get('decision') == 'rejected':
        return blocked('rejected')
    cells = line.get('reviewed_cells') if approved else line['cells']
    if cells is None or any(type(c.get('position')) is not int or c['position'] < 0
                            or c['position'] >= len(cells) or c['position'] >= len(line['cells']) for c in columns):
        return blocked('missing_or_invalid_current_value')
    meta['evidence']['columns'] = [{**c, 'raw_value': line['cells'][c['position']],
                                  'used_value': cells[c['position']]} for c in columns]
    if mode == 'approved' and not approved:
        return blocked('not_approved')
    # Đơn vị tiền của bảng không phải hệ số của EPS. Chặn ô EPS có số nếu
    # chưa xác định được đơn vị riêng; ô thật sự trống vẫn được tự tính từ
    # tử số tiền đã chuẩn hóa và mẫu số cổ phiếu có nguồn độc lập bên dưới.
    if (any(cells[c['position']].strip() for c in columns)
            and (table['metadata'].get('unit_evidence') or {}).get('unit') != 'VND'
            and not (statement_source_kind(report) == 'pdf_statement' and line.get('per_share_unit') == 'VND/share')):
        return blocked('eps_unit_not_confirmed')
    values = [source_number(cells[c['position']]) for c in columns if cells[c['position']].strip()]
    if not values or any(v is None for v in values):
        return blocked('inconsistent_statement_period' if excluded and not values else 'missing_or_invalid_current_value')
    if len(set(values)) != 1:
        return blocked('conflicting_current_columns')
    return result(values[0], status='available' if approved else 'preview',
                  warnings=['zero_basic_eps_in_ssc'] if values[0] == 0 else [], **meta)

def basic_eps(report, mode, *, year=None, derived=None):
    """Giữ EPS công bố và EPS tự tính độc lập, chỉ bổ sung ô thực sự thiếu.

    Ô 0 là dữ kiện nguồn, không coi là ô trống. Số tính khác số công bố phải
    được đối chiếu trước khi dùng Payout; không giải ngược EPS để tạo mẫu số.
    """
    reported = reported_basic_eps(report, mode, year=year)
    inputs = derived if derived is not None else financial_inputs(report, mode, year=year)
    calculation = inputs['calculated_basic_eps']
    reconciliation = reconcile(reported, calculation, per_share=True)
    input_conflicts = [code for code in ['net_income_total', 'net_income_parent', 'eps_earnings']
                       if inputs[code]['reconciliation']['status'] == 'different']
    empty = (reported.get('reason') == 'missing_or_invalid_current_value'
             and (reported.get('evidence') or {}).get('columns')
             and all(not c.get('used_value', '').strip() for c in reported['evidence']['columns']))
    if (reported['value'] is None and (reported.get('reason') == 'missing_basic_eps' or empty)
            and calculation['value'] is not None):
        # Root chỉ ghi ngữ cảnh; bằng chứng ô nằm ở từng toán hạng, không
        # gắn kết quả tự tính vào một ô dòng 70 không tồn tại.
        evidence = {k: v for k, v in reported['evidence'].items()
                    if k in {'source_sha256', 'source_url', 'ticker', 'scope', 'fiscal_year', 'report_published_date'}}
        return {**reported, **calculation, 'evidence': evidence, 'reported': reported,
                'calculation': calculation, 'reconciliation': reconciliation, 'financial_inputs': inputs,
                'input_value_conflicts': input_conflicts}
    return {**reported, 'value_origin': 'reported', 'calculation': calculation,
            'reconciliation': reconciliation, 'financial_inputs': inputs, 'input_value_conflicts': input_conflicts}
