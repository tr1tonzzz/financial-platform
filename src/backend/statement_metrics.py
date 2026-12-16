"""Phép đọc dòng BCTC và phép tính có điều kiện dùng chung cho các nhóm chỉ tiêu phân tích.

Mỗi nhóm (tăng trưởng và biên, dòng tiền tự do, sức khỏe tài chính) chỉ khai báo
dòng nguồn và công thức; cổng nguồn, kỳ, đơn vị, duyệt và lý do ô trống nằm ở đây
để mọi nhóm xử lý giống nhau. Số tính bằng Decimal 64 chữ số, chỉ làm tròn khi hiển thị.
"""
from decimal import Decimal, localcontext

from backend.analytics import result
from backend.dividends.financial import outflow
from backend.financial_derivations import read_fact, statement_source_kind


def statement_line(report, code, mode, year, definition):
    """Một dòng BCTC của năm `year`; `report` là None khi năm đó chưa chọn bản dữ liệu."""
    label = definition[0]
    if report is None:
        return result(reason='missing_report', label=label, unit='VND')
    if statement_source_kind(report) is None:
        return result(reason='unsupported_statement_source', label=label, unit='VND')
    return read_fact(report, code, mode, year, definition=definition)


def outflow_line(report, code, mode, year, label):
    """Độ lớn một dòng chi BCLCTT (CAPEX, chi trả chủ sở hữu) bằng bộ đọc của phân tích cổ tức.

    Dòng sai dấu hoặc thiếu giữ lý do của bộ đọc. Bộ đọc đó không gắn trạng thái
    xem thử nên đồng bộ ở đây, để số từ bảng chưa duyệt không hiện như số đã duyệt.
    """
    if report is None:
        return result(reason='missing_report', label=label, unit='VND')
    cell = {**outflow(report, code, mode, year=year), 'label': label}
    if cell['value'] is not None and cell.get('review_status') != 'approved':
        cell['status'] = 'preview'
    return cell


def computed(label, formula, unit, operands, *, value=None, reason=None):
    """Ô tính toán kèm toán hạng và nhãn để truy vết.

    Trạng thái duyệt là trạng thái yếu nhất của các toán hạng, để số ghép từ ô chưa
    duyệt không hiện như số đã duyệt.
    """
    approved = all(cell.get('review_status') == 'approved' for cell in operands.values())
    return result(value, reason, status='unavailable' if value is None else 'available' if approved else 'preview',
                  label=label, formula=formula, unit=unit, operands=list(operands),
                  operand_labels={code: cell.get('label') for code, cell in operands.items()},
                  value_origin='calculated', review_status='approved' if approved else 'source_unreviewed')


def _missing(operands):
    """Lý do của toán hạng đầu tiên chưa có số; ô tính giữ lý do gốc thay vì báo chung chung."""
    return next((cell.get('reason') or 'missing_value' for cell in operands.values() if cell['value'] is None), None)


def ratio(label, top, bottom, cells, *, unit='percent', invalid='nonpositive_denominator'):
    """`top / bottom` (× 100 với %), chỉ khi mẫu số dương; tử số được âm (lỗ vẫn giữ)."""
    operands = {top: cells[top], bottom: cells[bottom]}
    reason = _missing(operands)
    if reason is None and Decimal(cells[bottom]['value']) <= 0:
        reason = invalid
    value = None
    if reason is None:
        with localcontext() as context:
            context.prec = 64
            value = Decimal(cells[top]['value']) / Decimal(cells[bottom]['value']) * (100 if unit == 'percent' else 1)
    formula = f'{top} / {bottom}' + (' × 100' if unit == 'percent' else '')
    return computed(label, formula, unit, operands, value=value, reason=reason)


def total(label, codes, cells, *, signs=None):
    """Tổng có dấu của các ô tiền (mặc định cộng); thiếu một ô thì không tính."""
    signs = signs or [1] * len(codes)
    operands = {code: cells[code] for code in codes}
    reason = _missing(operands)
    value = None
    if reason is None:
        with localcontext() as context:
            context.prec = 64
            value = sum(Decimal(cells[code]['value']) * sign for code, sign in zip(codes, signs))
    formula = ' '.join(f'{"−" if sign < 0 else "+"} {code}' for code, sign in zip(codes, signs)).removeprefix('+ ')
    return computed(label, formula, 'VND', operands, value=value, reason=reason)
