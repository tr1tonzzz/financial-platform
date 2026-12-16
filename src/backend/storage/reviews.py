"""Duyệt và sửa số: thêm lịch sử quyết định, giữ số tiền chính xác và kiểm phiên bản để tránh ghi đè."""
from decimal import Decimal, localcontext
import re
from sqlalchemy import select
from .models import AuditEvent, Candidate, CandidateReview, DocumentVersion, ExtractionRun, ReportReview, FinancialStatement, StatementLine
from backend.extraction.normalization import UNIT_MULTIPLIERS
from backend.extraction.statements import number, BALANCE_RELATIONS


# Báo phiên bản quyết định đã đổi để API yêu cầu người dùng tải lại thay vì ghi đè.
class ReviewConflict(ValueError):
    pass


def exact(value):
    return None if value is None else format(value, 'f')


# Dùng độ chính xác Decimal cao khi quy đổi đơn vị và kiểm phép cộng để tránh làm tròn số tiền lớn.
def calculate(left, right, operation):
    with localcontext() as context:
        context.prec = 64
        return left * right if operation == 'multiply' else left / right if operation == 'divide' else left + right


# Chuyển quyết định ORM thành dữ liệu trả API, giữ số tiền dạng chuỗi thay vì số thực.
def serialize(review):
    result = {'id': review.id, 'decision': review.decision, 'reviewer': review.reviewer,
              'reason': review.reason, 'created_at': review.created_at.isoformat()}
    if isinstance(review, CandidateReview):
        result.update(corrected_value=exact(review.corrected_value), change=review.change)
    if isinstance(review, ReportReview):
        result['cell_corrections'] = review.cell_corrections
    return result


# Yêu cầu quyết định, người duyệt và lý do hợp lệ trước khi bắt đầu ghi lịch sử.
def validate_review_input(decision, reviewer, reason):
    if decision not in {'approved', 'rejected'} or not reviewer.strip() or not reason.strip():
        raise ValueError('Cần quyết định, người duyệt và lý do rõ ràng.')
    if len(reviewer.strip()) > 120 or len(reason.strip()) > 2000:
        raise ValueError('Tên người duyệt hoặc lý do quá dài.')


# Lấy quyết định có ID mới nhất làm revision hiện hành để so với xác nhận từ giao diện.
def latest_candidate_review(db, candidate_id):
    return db.scalar(select(CandidateReview).where(CandidateReview.candidate_id == candidate_id)
                     .order_by(CandidateReview.id.desc()).limit(1))


# Kiểm số sửa nguyên VND và lý do, ghi thay đổi trước/sau hoặc giữ số sửa gần nhất nếu không có sửa mới.
def candidate_change(candidate, latest, correction):
    previous = latest.corrected_value if latest and latest.corrected_value is not None else candidate.value
    if correction is None:
        return (latest.corrected_value if latest else None), None
    raw = correction.get('value')
    reason = correction.get('reason', '').strip()
    # Số tiền Decimal được gửi dạng chuỗi; không nhận số thực, dấu phân nhóm hoặc tự làm tròn.
    if not isinstance(raw, str) or not re.fullmatch(r'-?\d{1,30}', raw) or not reason or len(reason) > 2000:
        raise ValueError('Số sửa phải là số nguyên VND (không dấu phân nhóm), tối đa 30 chữ số, kèm lý do sửa.')
    value = Decimal(raw)
    return value, {'before': exact(previous), 'after': exact(value), 'reason': reason,
                   'machine_value': exact(candidate.value), 'source_evidence': candidate.evidence.get('evidence')}


# Không cho duyệt giá trị thiếu hoặc không có bằng chứng/hash nguồn để đối chiếu.
def validate_candidate(db, candidate, corrected_value=None, *, rdp_confirmed=False):
    proof = candidate.evidence.get('evidence') or {}
    run = db.get(ExtractionRun, candidate.extraction_run_id)
    source = run.provenance.get('source') or db.get(DocumentVersion, run.document_version_id).source
    if source.get('source_format') == 'rdp_json_tables' and not rdp_confirmed:
        raise ValueError('Chưa xác minh bảng RDP với chứng từ nguồn. Hãy xác nhận trong mục Duyệt bộ dữ liệu.')
    if (candidate.value is None and corrected_value is None) or not proof or not source.get('sha256'):
        raise ValueError('Không duyệt số thiếu hoặc không có bằng chứng nguồn.')


# Khóa một ứng viên, kiểm revision rồi thêm quyết định mới mà không sửa dữ liệu máy trích.
def review_candidate(sessions, candidate_id, decision, reviewer, reason, expected_revision, correction=None):
    validate_review_input(decision, reviewer, reason)
    if correction is not None and decision != 'approved':
        raise ValueError('Sửa số được lưu cùng quyết định duyệt; từ chối không sửa số.')
    with sessions.begin() as db:
        # Khóa chỉ tiêu kể cả lần duyệt đầu để các tab ghi đồng thời không âm thầm ghi đè quyết định.
        candidate = db.scalar(select(Candidate).where(Candidate.id == candidate_id).with_for_update())
        if candidate is None:
            raise LookupError('Không tìm thấy chỉ tiêu.')
        latest = latest_candidate_review(db, candidate_id)
        if (latest.id if latest else 0) != expected_revision:
            raise ReviewConflict('Chỉ tiêu đã có quyết định mới. Tải lại trước khi duyệt.')
        corrected, change = candidate_change(candidate, latest, correction)
        if decision == 'approved':
            validate_candidate(db, candidate, corrected)
        review = CandidateReview(candidate_id=candidate_id, decision=decision, reviewer=reviewer.strip(),
                                 reason=reason.strip(), corrected_value=corrected, change=change)
        db.add(review)
        db.flush()
        result = serialize(review)
    return result


def approve_core_metrics(sessions, run_id, reviewer, reason, expected_revisions, corrections=None):
    """Duyệt/sửa lại sáu chỉ tiêu trong một giao dịch, giữ mọi revision và các bảng nguồn."""
    from backend.extraction.parser import RULES
    validate_review_input('approved', reviewer, reason)
    corrections = corrections or {}
    with sessions.begin() as db:
        # Dùng cùng thứ tự khóa với duyệt bộ dữ liệu và xóa lượt xử lý.
        run = db.scalar(select(ExtractionRun).where(ExtractionRun.id == run_id).with_for_update())
        if run is None:
            raise LookupError('Không tìm thấy bản dữ liệu.')
        candidates = db.scalars(select(Candidate).where(Candidate.extraction_run_id == run_id)
                               .order_by(Candidate.id).with_for_update()).all()
        if len(candidates) != len(RULES) or {c.metric_code for c in candidates} != set(RULES):
            raise ValueError('Bản dữ liệu chưa đủ đúng sáu chỉ tiêu.')
        ids = {str(c.id) for c in candidates}
        if set(expected_revisions) != ids or not set(corrections).issubset(ids):
            raise ReviewConflict('Bộ chỉ tiêu đã thay đổi. Tải lại trước khi duyệt.')
        decisions = []
        for candidate in candidates:
            latest = latest_candidate_review(db, candidate.id)
            if (latest.id if latest else 0) != expected_revisions[str(candidate.id)]:
                raise ReviewConflict('Chỉ tiêu đã có quyết định mới. Tải lại trước khi duyệt cả sáu chỉ tiêu.')
            # Sửa mới được ghi ở revision mới; khi không sửa thì giữ số đang dùng, không quay về số máy trích.
            corrected, change = candidate_change(candidate, latest, corrections.get(str(candidate.id)))
            validate_candidate(db, candidate, corrected)
            decisions.append(CandidateReview(candidate_id=candidate.id, decision='approved',
                reviewer=reviewer.strip(), reason=reason.strip(), corrected_value=corrected, change=change))
        db.add_all(decisions)
        db.flush()
        result = {'run_id': run_id, 'reviews': [serialize(review) for review in decisions]}
    return result


# Kiểm vị trí và số sửa từng ô thuộc run, giữ số nguồn và chặn hai sửa đổi trùng ô trong một yêu cầu.
def table_corrections(db, run_id, requested, previous):
    result = dict(previous or {})
    seen = set()
    for item in requested or []:
        table = db.scalar(select(FinancialStatement).where(FinancialStatement.extraction_run_id == run_id,
                                                          FinancialStatement.statement_key == item['statement_key']))
        if table is None or table.context.get('applicable') is False:
            raise ValueError('Ô sửa không thuộc bảng áp dụng của bản dữ liệu.')
        line = db.scalar(select(StatementLine).where(StatementLine.statement_id == table.id,
                                                    StatementLine.position == item['row_position']))
        column = item['column_position']
        valid_code = line is not None and (re.fullmatch(r'\d+[a-zA-Z]?', line.row_code)
                     or (table.context.get('context_status') == 'unverified_table_filing_link'
                         and re.fullmatch(r'r\d+', line.row_code) and any(line.evidence['cells']))
                     or (table.statement_type == 'eps_note' and re.fullmatch(r'NOTE\d+', line.row_code)))
        if not valid_code or not isinstance(column, int) or not 0 <= column < len(line.evidence['cells']):
            raise ValueError('Vị trí ô sửa không hợp lệ; không sửa dòng tiêu đề.')
        raw, reason = item['value'].strip(), item['reason'].strip()
        numeric = number(raw)
        if numeric is None or len(numeric.as_tuple().digits) > 30 or not reason or len(reason) > 2000:
            raise ValueError('Ô sửa phải là số theo định dạng nguồn, tối đa 30 chữ số, kèm lý do.')
        key = f'{table.statement_key}:{line.position}:{column}'
        if key in seen:
            raise ValueError('Một ô không được có hai đề xuất sửa trong cùng quyết định.')
        seen.add(key)
        old = result.get(key, {}).get('value', line.evidence['cells'][column])
        result[key] = {**item, 'value': raw, 'before': old, 'machine_value': line.evidence['cells'][column],
                       'numeric_value': str(numeric), 'source_row_code': line.row_code}
    return result


def mapped_candidate_correction(candidate, cells):
    """Số sửa ở ô nguồn kỳ hiện tại phải được ánh xạ vào chỉ tiêu lõi tương ứng để không lệch nhau."""
    proof = candidate.evidence.get('evidence') or {}
    changed = [cells[f'{proof.get("statement_key")}:{proof.get("row_position")}:{column["position"]}']
               for column in proof.get('columns', [])
               if f'{proof.get("statement_key")}:{proof.get("row_position")}:{column["position"]}' in cells]
    if not changed:
        return None
    multiplier = UNIT_MULTIPLIERS.get(proof.get('raw_unit'))
    if multiplier is None:
        raise ValueError('Không xác định được đơn vị ô sửa cho chỉ tiêu lõi.')
    values = {calculate(Decimal(cell['numeric_value']), multiplier, 'multiply') for cell in changed}
    if len(values) != 1:
        raise ValueError('Các cột hiện tại của chỉ tiêu sau sửa không khớp nhau.')
    value = values.pop()
    if value != value.to_integral_value():
        raise ValueError('Giá trị chuẩn hóa chỉ tiêu lõi phải là số nguyên VND.')
    return {'value': exact(value.to_integral_value()), 'reason': ' | '.join(c['reason'] for c in changed)[:2000]}


# Đồng bộ số sửa chỉ tiêu với ô bảng, kiểm phép cộng và ghi toàn bộ quyết định cùng revision snapshot.
def approve_report(sessions, run_id, reviewer, reason, expected_revisions, corrections=None, cell_corrections=None,
                   confirm_rdp_source=False):
    from backend.extraction.parser import RULES
    validate_review_input('approved', reviewer, reason)
    corrections = corrections or {}
    with sessions.begin() as db:
        run = db.scalar(select(ExtractionRun).where(ExtractionRun.id == run_id).with_for_update())
        if run is None:
            raise LookupError('Không tìm thấy bản dữ liệu.')
        version = db.get(DocumentVersion, run.document_version_id)
        source = run.provenance.get('source') or version.source
        is_rdp = source.get('source_format') == 'rdp_json_tables'
        if is_rdp:
            from backend.collection.rdp import disclosure_page_url
            disclosure = disclosure_page_url(source.get('selected_record_id'))
            if not disclosure or confirm_rdp_source is not True:
                raise ValueError('Cần mở công bố SSC và xác nhận bảng RDP khớp chứng từ trước khi duyệt.')
        candidates = db.scalars(select(Candidate).where(Candidate.extraction_run_id == run_id)
                               .order_by(Candidate.id).with_for_update()).all()
        ids = {str(c.id) for c in candidates}
        if len(candidates) != len(RULES) or {c.metric_code for c in candidates} != set(RULES):
            raise ValueError('Bộ dữ liệu chưa đủ sáu chỉ tiêu; không thể duyệt toàn bộ.')
        if set(expected_revisions) != ids or not set(corrections).issubset(ids):
            raise ReviewConflict('Bộ chỉ tiêu gửi lên không khớp bản dữ liệu. Tải lại trước khi duyệt.')
        previous = db.scalar(select(ReportReview).where(ReportReview.extraction_run_id == run_id).order_by(ReportReview.id.desc()).limit(1))
        cells = table_corrections(db, run_id, cell_corrections, previous.cell_corrections if previous else {})
        decisions = []
        for candidate in candidates:
            latest = latest_candidate_review(db, candidate.id)
            if (latest.id if latest else 0) != expected_revisions[str(candidate.id)]:
                raise ReviewConflict('Bản dữ liệu có quyết định mới. Tải lại trước khi duyệt toàn bộ.')
            correction = corrections.get(str(candidate.id))
            requested_keys = {f'{c["statement_key"]}:{c["row_position"]}:{c["column_position"]}' for c in cell_corrections or []}
            mapped = mapped_candidate_correction(candidate, {k: v for k, v in cells.items() if k in requested_keys})
            if correction and mapped and Decimal(correction['value']) != Decimal(mapped['value']):
                raise ValueError('Số sửa chỉ tiêu lõi không khớp ô bảng nguồn đã sửa.')
            corrected, change = candidate_change(candidate, latest, correction or mapped)
            validate_candidate(db, candidate, corrected, rdp_confirmed=is_rdp)
            # Nếu nhập số sửa trực tiếp cho chỉ tiêu lõi, áp số sửa lên các ô nguồn tương ứng trong bản xem đã duyệt.
            proof = candidate.evidence.get('evidence') or {}
            if corrected is not None and proof.get('statement_key'):
                unit = UNIT_MULTIPLIERS.get(proof.get('raw_unit'))
                if unit is None:
                    raise ValueError('Thiếu đơn vị để ánh xạ số sửa về bảng.')
                for column in proof.get('columns', []):
                    key = f'{proof["statement_key"]}:{proof["row_position"]}:{column["position"]}'
                    source_value = exact(calculate(corrected, unit, 'divide'))
                    existing = cells.get(key, {})
                    if existing and number(existing['value']) == Decimal(source_value) and key not in requested_keys and change is None:
                        continue
                    cells[key] = {'statement_key': proof['statement_key'], 'row_position': proof['row_position'],
                                  'column_position': column['position'], 'value': source_value,
                                  'reason': (change or (latest.change if latest else None) or {}).get('reason', reason),
                                  'machine_value': existing.get('machine_value', proof.get('raw_value')),
                                  'before': existing.get('before') if key in requested_keys else existing.get('value', proof.get('raw_value')),
                                  'entered_value': existing.get('value') if key in requested_keys else source_value,
                                  'numeric_value': source_value}
            decisions.append((candidate, corrected, change))
        # Không bỏ qua chênh lệch phép cộng bảng nguồn chỉ vì sáu chỉ tiêu đã được duyệt.
        # Kiểm lại các ô liên quan sau sửa bằng số chính xác theo đơn vị nguồn.
        tables = db.scalars(select(FinancialStatement).where(FinancialStatement.extraction_run_id == run_id)).all()
        from backend.extraction.statements import validate_statement_periods
        reviewed_tables = []
        for table in tables:
            lines = db.scalars(select(StatementLine).where(StatementLine.statement_id == table.id)).all()
            reviewed_tables.append({'key': table.statement_key, 'statement_type': table.statement_type,
                                    'columns': table.columns, 'metadata': table.context,
                                    'lines': [{**line.evidence, 'code': line.row_code, 'label': line.label,
                                               'reviewed_cells': [
                                        cells.get(f'{table.statement_key}:{line.position}:{i}', {}).get('value', value)
                                        for i, value in enumerate(line.evidence['cells'])]} for line in lines]})
        method = run.provenance.get('processing', {}).get('cash_flow_method')
        if is_rdp:
            from backend.extraction.rdp import check_reviewed_balance, reviewed_context, review_cash_flow_method
            method = review_cash_flow_method(reviewed_tables)
            reviewed_tables = reviewed_context(reviewed_tables, method)
            check_reviewed_balance(reviewed_tables)
        _, period_checks = validate_statement_periods(reviewed_tables, method, reviewed=True)
        current_checks = [c for c in period_checks if c['column_role'] == 'current']
        if any(c['status'] == 'different' for c in current_checks) and not any(c['status'] == 'matched' for c in current_checks):
            raise ValueError('Lợi nhuận trước thuế KQKD không khớp LCTT gián tiếp cùng năm; cần đối chiếu kỳ trước khi duyệt toàn bộ.')
        for table in tables if not is_rdp else []:
            if table.statement_key != 'BCDKT':
                continue
            lines = db.scalars(select(StatementLine).where(StatementLine.statement_id == table.id)).all()
            for column in range(min(2, len(table.columns))):
                for codes in BALANCE_RELATIONS.values():
                    values = []
                    for code in codes:
                        matches = [r for r in lines if r.row_code == code]
                        if len(matches) != 1:
                            break
                        line = matches[0]
                        raw = cells.get(f'{table.statement_key}:{line.position}:{column}', {}).get('value', line.evidence['cells'][column])
                        values.append(number(raw))
                    if len(values) == 3 and all(v is not None for v in values) and values[0] != calculate(values[1], values[2], 'add'):
                        raise ValueError('Bảng sau sửa còn chênh lệch phép cộng; cần đối chiếu trước khi duyệt toàn bộ.')
        if not any(t.statement_key == 'BCDKT' for t in tables) and any(c.get('status') == 'fail' for c in run.provenance.get('processing', {}).get('balance_checks') or []):
            raise ValueError('Bảng nguồn còn chênh lệch phép cộng; cần đối chiếu trước khi duyệt toàn bộ.')
        revisions = {}
        for candidate, corrected, change in decisions:
            review = CandidateReview(candidate_id=candidate.id, decision='approved', reviewer=reviewer.strip(), reason=reason.strip(),
                                     corrected_value=corrected, change=change)
            db.add(review)
            db.flush()
            revisions[str(candidate.id)] = review.id
        snapshot = ReportReview(extraction_run_id=run_id, decision='approved', reviewer=reviewer.strip(), reason=reason.strip(),
                                candidate_revisions=revisions, cell_corrections=cells)
        db.add(snapshot)
        db.flush()
        if is_rdp:
            db.add(AuditEvent(event_type='rdp_source_confirmed', entity_id=run_id, actor=reviewer.strip(),
                payload={'report_review_id': snapshot.id, 'disclosure_url': disclosure,
                         'source_sha256': source['sha256'], 'cash_flow_method': method, 'reason': reason.strip()}))
        result = {**serialize(snapshot), 'run_id': run_id, 'candidate_revisions': revisions}
    return result


# Chỉ công nhận duyệt bộ khi snapshot vẫn khớp tất cả revision chỉ tiêu hiện hành.
def effective_report_review(review, current_revisions):
    return review is not None and review.candidate_revisions == current_revisions
