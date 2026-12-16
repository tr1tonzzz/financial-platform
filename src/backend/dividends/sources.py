"""Lập kế hoạch dùng bảng SSC và các mục cần đối chiếu PDF thủ công.

Module không đọc kho OCR hoặc chọn số PDF để lấp khoảng trống bảng SSC.
"""
from decimal import Decimal

from backend.financial_derivations import statement_source_kind, financial_inputs
from backend.metrics import DEFINITIONS, OUTFLOWS


def legacy_dividend_source_policy():
    """Hợp đồng nguồn cho luồng hiện hành; lưu cùng phiên thu, không gán lại cho bản cũ.

    CafeF hiện chỉ có bộ trích/ghép ngày GDKHQ đã kiểm chứng. Mở thêm loại
    dữ liệu phải bổ sung adapter và kiểm thử tương ứng, không tự đổi nguồn
    cho EPS, DPS hoặc coi lịch sử tỷ lệ trên CafeF là tổng cổ tức cả năm.
    """
    return {
        'schema_version': 2,
        'mode': 'fixed_field_sources',
        'assignments': [
            {'provider': 'vsdc', 'label': 'Quyền và sự kiện cổ tức',
             'fields': ['published_date', 'record_date', 'scheduled_payment_date', 'par_value_vnd',
                        'total_dps_vnd', 'components', 'share_ratio', 'share_change',
                        'share_distributions', 'annual_cash_totals', 'amendment_status', 'reference_dates']},
            {'provider': 'cafef', 'label': 'Ngày giao dịch không hưởng quyền', 'fields': ['ex_date']},
            {'provider': 'ssc_table', 'label': 'BCTC, EPS và dòng tiền',
             'fields': [*DEFINITIONS, *OUTFLOWS, 'basic_eps', 'net_income_parent']},
            {'provider': 'ssc', 'label': 'Nghị quyết và chứng từ chính sách cổ tức',
             'fields': ['policy_document', 'annual_cash_policy']},
        ],
        'rules': ['Mỗi loại dữ liệu có một nguồn thu cố định, áp dụng chung cho mọi doanh nghiệp.',
                  'Thiếu hoặc lỗi tại nguồn được quy định thì ghi rõ trạng thái; không tự chuyển nguồn.',
                  'Ngày GDKHQ lấy từ CafeF và ghép với đợt quyền VSDC theo mã, loại quyền, tỷ lệ và khoảng ngày.',
                  'Dữ kiện trùng loại từ nguồn khác chỉ dùng đối chiếu; mâu thuẫn chưa được giải quyết thì chưa sử dụng.',
                  'Tổng năm, cơ sở cổ phiếu và tiền thực nhận cần bằng chứng riêng, không tự xác nhận từ việc ghép nguồn.'],
    }



def dividend_source_policy():
    """Current official-source contract; old snapshots retain their recorded policy."""
    return {
        'schema_version': 3, 'mode': 'official_sources',
        'assignments': [
            {'provider': 'vsdc', 'label': 'Quyền và sự kiện cổ tức',
             'fields': ['published_date', 'record_date', 'scheduled_payment_date', 'ex_date',
                        'par_value_vnd', 'total_dps_vnd', 'components', 'share_ratio', 'share_change',
                        'share_distributions', 'annual_cash_totals', 'amendment_status', 'reference_dates']},
            {'provider': 'ssc_rdp', 'label': 'Bảng tài chính và chứng từ chính sách SSC RDP',
             'fields': [*DEFINITIONS, *OUTFLOWS, 'basic_eps', 'net_income_parent', 'policy_document', 'annual_cash_policy']},
        ],
        'rules': ['Không thu mới CafeF; nguồn lịch sử giữ nguyên nhãn và hash.',
                  'Ngày GDKHQ chỉ dùng khi chứng từ chính thức nêu rõ; thiếu thì để trống, không suy từ ngày ĐKCC.',
                  'Bảng RDP chưa xác minh liên kết với bản công bố thì chưa được duyệt hoặc dùng phân tích.',
                  'Nghị quyết, tổng cổ tức năm và sự kiện thực hiện quyền cần đối chiếu riêng.'],
    }


def ssc_source_plan(selected, mode, *, ledger=None, requested_years=None):
    """Giữ đúng bảng SSC đã chọn, trả nhu cầu đối chiếu mà không lấy số PDF.

    Kế hoạch nguồn nằm trong snapshot để khi mở lại có thể biết chính xác
    số nào đã dùng và mục nào cần người dùng kiểm tra ở chứng từ đính kèm.
    """
    plan = []
    selected_years = {r['fiscal_year'] for r in selected}
    for report in selected:
        if statement_source_kind(report) != 'ssc_table':
            raise ValueError('Luồng phân tích SSC chỉ nhận bảng SSC; PDF dùng để đối chiếu thủ công')
        years = [report['fiscal_year']]
        previous = report['fiscal_year'] - 1
        if requested_years is not None and previous in requested_years and previous not in selected_years:
            years.insert(0, previous)
        checks = []
        for year in years:
            reasons = manual_requirements(report, mode, year=year)
            if requires_eps_note(ledger, report, year):
                reasons.append('eps_share_basis_note')
            checks.append({'year': year, 'reasons': reasons})
        plan.append({'year': report['fiscal_year'], 'selected_run_id': report['run_id'],
                     'primary_run_id': report['run_id'], 'primary_source': 'ssc_table',
                     'primary_sha256': report['sha256'], 'supplement_run_id': None,
                     'supplement_sha256': None, 'policy': 'ssc_only',
                     'attachment_role': 'manual_cross_check',
                     'attachment_sha256': (report.get('source') or {}).get('attachment_sha256'),
                     'manual_checks_by_year': checks})
    return plan


def requires_eps_note(ledger, report, year=None):
    """Chỉ xét sự kiện nằm trong khoảng năm EPS tới các đợt tiền mặt liên quan."""
    if ledger is None:
        return False
    from .events import resolve_events, SHARE_KINDS, cash_components
    from .basis import relevant_events
    from .financial import basic_eps
    active = resolve_events(ledger)['active']
    year = report['fiscal_year'] if year is None else year
    dates = [c['record_date'] for c in cash_components(active, year) if c.get('record_date')]
    published = basic_eps(report, 'preview').get('evidence', {}).get('report_published_date')
    end = max([f'{year}-12-31', *dates, *([published] if published else [])])
    events = [n for n in active if n['kind'] in SHARE_KINDS]
    return bool(relevant_events(events, f'{year}-01-01', end, report['ticker']))


def manual_requirements(report, mode='preview', *, year=None):
    """Ô EPS 0 cần kiểm tra chứng từ, không tự coi là thiếu hoặc sửa thành số khác."""
    from .financial import basic_eps, outflow
    from backend.analytics import facts
    year = report['fiscal_year'] if year is None else year
    eps = basic_eps(report, mode, year=year)
    missing = []
    if eps['value'] is None:
        missing.append('missing_basic_eps')
    elif Decimal(eps['value']) == 0:
        missing.append('zero_eps_requires_source_check')
    derived = financial_inputs(report, mode, year=year)
    core_cfo = facts(report, mode)['cfo'] if year == report['fiscal_year'] else derived['cfo']
    if derived['cfo']['value'] is None and core_cfo['value'] is None:
        missing.append('missing_cfo')
    for code in ['capex', 'distribution']:
        if outflow(report, code, mode, year=year)['value'] is None:
            missing.append('missing_' + code)
    return missing
