"""Tìm bằng chứng tổng năm còn thiếu sau khi đã đọc thông báo VSDC.

SSC không là luồng thu thông báo quyền thứ hai. Nghị quyết được đọc trước,
báo cáo thường niên chỉ bổ sung khi vẫn thiếu điều khoản tổng năm. Chứng
từ và kết quả trích luôn chờ duyệt; không suy năm lợi nhuận từ năm họp.
"""
from decimal import Decimal, localcontext
from datetime import datetime
import re

from .models import CollectionError, fold


def disclosure_role(record):
    """Chọn loại bằng chứng cần tìm, không suy nội dung từ tên tài liệu.

    Bỏ bản thông báo thực hiện quyền trên SSC vì VSDC đã thu phần đó.
    Tờ trình và báo cáo ESG không thay nghị quyết/phần tổng kết cổ tức.
    """
    kind, title = fold(record['cells'][3]), fold(record['cells'][5])
    if re.search(r'to trinh|du kien|proposal|draft|esg|phat trien ben vung|sustainab', title):
        return None
    value = kind+' '+title
    resolution = re.search(r'nghi quyet|resolution', value)
    if resolution and re.search(r'dai hoi|dhdcd|\bagm\b|general meeting', value):
        return 'annual_resolution'
    # HĐQT chỉ là ứng viên chính sách khi trích yếu nói về phân phối lợi
    # nhuận/tổng năm; không tải thêm nghị quyết cho từng đợt đã có ở VSDC.
    if (resolution and re.search(r'phan phoi loi nhuan|profit distribution|'
                                 r'(?:tong|ca nam).*co tuc|annual.*dividend|'
                                 r'khong.*(?:co tuc|tien mat)|no cash dividend', title)):
        return 'annual_resolution'
    if re.search(r'bao cao thuong nien|annual report', value):
        return 'annual_report'
    return None


def relevant_disclosure(record, start_year, as_of):
    cells = record['cells']
    try:
        published = datetime.strptime(cells[6], '%d/%m/%Y').date().isoformat()
    except ValueError as error:
        raise CollectionError('unresolved_disclosure_date', 'Ngày công bố chứng từ SSC chưa xác định') from error
    if not f'{start_year-1}-01-01' <= published <= as_of:
        return False
    return disclosure_role(record) is not None


def missing_policy_years(payload):
    """Thiếu bằng chứng tổng năm, độc lập với trạng thái người duyệt.

    Tổng cộng các đợt không chứng minh đủ năm. Chỉ tránh thu bổ sung khi
    có điều khoản tổng năm rõ, không mâu thuẫn và khớp số đợt đã đọc.
    Không dùng bản sửa/hủy chưa giải quyết để dừng tìm bằng chứng.
    """
    from backend.dividends.events import CASH_KINDS, resolve_events, cash_components, cash_conflicts
    from backend.dividends.review import annual_total_candidates
    from backend.extraction.dividends import cash_blockers
    from backend.extraction.dividend_policy import document_policy_candidates

    years = set(range(payload['start_year'], payload['end_year']+1))
    if (not payload.get('catalog_complete') or payload.get('pages_visited') != payload.get('expected_pages')):
        return sorted(years)
    book = resolve_events({'payload': payload})
    if book['pending_amendments']:
        return sorted(years)
    notices = [n for n in book['active'] if n['kind'] in CASH_KINDS]
    # Chứng từ chính sách có nguồn thu cố định là SSC. Tin VSDC có tổng năm
    # vẫn là dữ kiện đối chiếu, không thay bộ chứng từ chính sách đã được giao.
    facts = document_policy_candidates(payload)
    if (payload.get('data_source_policy') or {}).get('mode') != 'fixed_field_sources':
        facts = [*annual_total_candidates(payload, [n for n in notices if not cash_blockers(n)]), *facts]
    missing = []
    for year in sorted(years):
        if any(cash_blockers(n) and (not n['components'] or any(c['profit_year'] == year for c in n['components']))
               for n in notices):
            missing.append(year)
            continue
        annual = {(f.get('decision', 'cash_dividend_total'), f.get('total_dps_vnd', '0'))
                  for f in facts if f['profit_year'] == year}
        components = cash_components(notices, year)
        with localcontext() as context:
            context.prec = 64
            observed = sum((Decimal(c['dps_vnd']) for c in components), Decimal(0))
        if (len(annual) != 1 or cash_conflicts(components)
                or observed != Decimal(next(iter(annual))[1])):
            missing.append(year)
    return missing


def supplement_collection(payload, registry, workspace, *, enabled=False):
    """Luồng thường lệ chỉ VSDC + BCTC đã thu, không mở danh mục SSC khác.

    Tìm nghị quyết/BCTN là thao tác bổ sung có chủ đích, độc lập với quyền
    xem và tính các đợt đã công bố. Không ghi thêm sự kiện hay cấp duyệt.
    """
    if enabled:
        supplemental = collect_disclosures(payload['ticker'], payload['start_year'], payload['as_of'],
                                           registry, workspace, payload=payload)
    else:
        supplemental = {'status': 'not_requested', 'documents': [], 'catalogs': [], 'provenance': [], 'errors': [],
                        'selection': {'method': 'vsdc_and_financial_statements', 'requested_years': [],
                                      'remaining_years': missing_policy_years(payload)}}
    payload['supplementary_disclosures'] = {k: v for k, v in supplemental.items()
                                          if k not in {'provenance', 'disclosure_evidence'}}
    payload['provenance'].extend(supplemental['provenance'])
    if supplemental.get('disclosure_evidence') is not None:
        payload['disclosure_evidence'] = supplemental['disclosure_evidence']
    return supplemental


def collect_disclosures(ticker, start_year, as_of, registry, workspace, *, payload):
    from .rdp_disclosures import collect_disclosures as collect_rdp
    return collect_rdp(ticker, start_year, as_of, registry, workspace, payload=payload)
