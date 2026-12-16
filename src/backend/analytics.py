"""Phân tích BCTC năm hợp nhất từ các bản dữ liệu được chọn rõ ràng."""
from datetime import date
from decimal import Decimal, localcontext
import hashlib
import json
from statistics import median

from backend.extraction.parser import RULES
from backend.metrics import DEFINITIONS
from backend.extraction.statements import metric_period_issue

FORMULA_VERSION = 'annual-core-v5-dividend-capacity'
MAX_COMPARISON_COMPANIES = 5
RATIOS = {
    'cash_conversion': ('Dòng tiền kinh doanh / LNST', 'cfo', 'net_income_total', 'multiple'),
    'cash_to_assets': ('Tiền và tương đương tiền / Tổng tài sản', 'cash_equivalents', 'total_assets', 'percent'),
    'liabilities_to_assets': ('Nợ phải trả / Tổng tài sản', 'total_liabilities', 'total_assets', 'percent'),
    'equity_to_assets': ('Vốn chủ sở hữu / Tổng tài sản', 'total_equity', 'total_assets', 'percent'),
}


def exact(value):
    return None if value is None else format(value, 'f')


def result(value=None, reason=None, **metadata):
    return {'value': exact(value), 'status': 'available' if value is not None else 'unavailable',
            'reason': reason, **metadata}


def number(value):
    """Số VND lưu dạng chuỗi integer; không đưa float vào phép tính tài chính."""
    if value is None:
        return None
    amount = Decimal(value)
    return amount if amount.is_finite() else None


def period(metric, year):
    evidence = metric.get('evidence') or {}
    instant = metric['metric_code'] not in {'net_income_total', 'cfo'}
    if instant:
        return evidence.get('period_kind') == 'instant' and evidence.get('as_of_date') == f'{year}-12-31'
    start, end = evidence.get('period_start'), evidence.get('period_end')
    # Lát cắt hiện tại chỉ nhận năm lịch trọn vẹn; không gán tăng trưởng năm cho kỳ ngắn/chuyển niên độ.
    return (evidence.get('period_kind') == 'duration'
            and start == date(year, 1, 1).isoformat() and end == date(year, 12, 31).isoformat())


def facts(report, mode):
    output = {}
    metrics = {m['metric_code']: m for m in report['metrics']}
    for code in RULES:
        metric = metrics.get(code)
        reason, value = None, None
        if metric is None:
            reason = 'missing_metric'
        elif any((metric.get('evidence') or {}).get(key) != report[key] for key in ['ticker', 'fiscal_year', 'scope']):
            reason = 'incompatible_context'
        elif not period(metric, report['fiscal_year']):
            reason = 'incompatible_period'
        elif metric.get('unit') != 'VND':
            reason = 'incompatible_unit'
        elif metric_period_issue(metric, report.get('processing', {}).get('period_checks', [])):
            reason = 'inconsistent_statement_period'
        elif mode == 'approved' and metric.get('review_status') != 'approved':
            reason = 'not_approved'
        elif mode == 'preview' and metric.get('review_status') == 'rejected':
            reason = 'rejected'
        else:
            # Xem thử dùng số đang hiển thị, kể cả correction; không tự cấp quyền duyệt.
            value = number(metric.get('approved_value') if mode == 'approved' else metric.get('value'))
            if value is None:
                reason = metric.get('reason') or 'missing_value'
        output[code] = result(value, reason, candidate_id=metric.get('id') if metric else None,
                              review_revision=metric.get('review_revision') if metric else None,
                              review_status=metric.get('review_status') if metric else None,
                              value_origin=metric.get('value_origin') if metric else None,
                              evidence=metric.get('evidence', {}) if metric else {})
    return output


def divide(top, bottom, scale=1):
    if top['value'] is None or bottom['value'] is None:
        return result(reason='unavailable_operands')
    denominator = number(bottom['value'])
    if denominator <= 0:
        return result(reason='nonpositive_denominator')
    return result(number(top['value']) / denominator * scale)


def changes(current, previous, consecutive=True):
    if not consecutive:
        return {'delta': result(reason='missing_previous_year'), 'growth': result(reason='missing_previous_year')}
    if current['value'] is None or previous['value'] is None:
        return {'delta': result(reason='unavailable_operands'), 'growth': result(reason='unavailable_operands')}
    delta = number(current['value']) - number(previous['value'])
    return {'delta': result(delta), 'growth': divide(result(delta), previous, 100)}


def statement_sections():
    """Các nhóm chỉ tiêu đọc từ bảng BCTC, theo thứ tự hiện trong bảng: (mã, hàm tính một năm).

    Nạp muộn vì các module này dùng `result` của module hiện tại. Thêm nhóm mới chỉ cần
    thêm một dòng ở đây; bảng, biến động và so sánh tự nhận mã.
    """
    from backend.asset_structure import CODES as ASSETS, asset_structure
    from backend.dividend_capacity import CODES as DIVIDEND, dividend_capacity
    from backend.financial_position import CODES as POSITION, financial_position
    from backend.free_cash_flow import CODES as CASH, free_cash_flow
    from backend.profitability import CODES as PROFIT, profitability
    return [(PROFIT, profitability), (CASH, free_cash_flow), (DIVIDEND, dividend_capacity),
            (POSITION, financial_position), (ASSETS, asset_structure)]


def analyze_reports(reports, mode='approved', kind='analysis', baseline=None,
                    requested_years=None, comparison_group=None):
    """Tạo kết quả tự chứa operands/revision/hash; không tự chọn bản mới nhất hoặc điền số thiếu."""
    if mode not in {'approved', 'preview'} or kind not in {'analysis', 'comparison'}:
        raise ValueError('Chế độ phân tích không hợp lệ')
    if not reports or len(reports) > 100:
        raise ValueError('Chọn dữ liệu trong phạm vi tối đa 100 bản')
    if len({r['run_id'] for r in reports}) != len(reports):
        raise ValueError('Bản dữ liệu bị chọn lặp')
    keys = [(r['ticker'], r['fiscal_year']) for r in reports]
    if len(set(keys)) != len(keys):
        raise ValueError('Mỗi doanh nghiệp/năm chỉ chọn một phiên bản để tránh trộn nguồn')
    if any(r['scope'] != 'consolidated' for r in reports):
        raise ValueError('Chỉ phân tích BCTC hợp nhất')
    tickers = sorted({r['ticker'] for r in reports})
    if comparison_group is not None and (kind != 'comparison'
            or not set(tickers) <= set(comparison_group['tickers'])):
        raise ValueError('Doanh nghiệp được chọn không thuộc nhóm so sánh')
    if kind == 'analysis' and len(tickers) != 1:
        raise ValueError('Chỉ phân tích một doanh nghiệp mỗi lần')
    if kind == 'comparison' and not 2 <= len(tickers) <= MAX_COMPARISON_COMPANIES:
        raise ValueError(f'Chọn từ 2 đến {MAX_COMPARISON_COMPANIES} doanh nghiệp để so sánh')
    if kind == 'comparison' and baseline not in tickers:
        raise ValueError('Chọn một doanh nghiệp trong nhóm làm mốc so sánh')
    years = requested_years or list(range(min(r['fiscal_year'] for r in reports), max(r['fiscal_year'] for r in reports) + 1))
    if len(years) > 20:
        raise ValueError('Chọn giai đoạn tối đa 20 năm')
    sections = statement_sections()
    section_codes = [code for codes, _ in sections for code in codes]
    by_key = {(r['ticker'], r['fiscal_year']): r for r in reports}
    series = []
    with localcontext() as precision:
        precision.prec = 64
        for ticker in tickers:
            points = []
            for year in years:
                report = by_key.get((ticker, year))
                values = facts(report, mode) if report else {code: result(reason='missing_report') for code in RULES}
                # Các nhóm đọc từ bảng BCTC đứng trước các tỷ số cơ cấu trong bảng.
                ratios = {code: cell for _, build in sections for code, cell in build(report, mode, year).items()}
                for code, (label, top, bottom, unit) in RATIOS.items():
                    ratios[code] = {**divide(values[top], values[bottom], 100 if unit == 'percent' else 1),
                                    'label': label, 'formula': f'{top} / {bottom}' + (' × 100' if unit == 'percent' else ''),
                                    'unit': unit, 'operands': [top, bottom]}
                previous = points[-1] if points else None
                consecutive = previous is not None and previous['run_id'] is not None
                movement = {code: changes(value, previous['metrics'][code] if previous else result(),
                                          consecutive=consecutive)
                            for code, value in values.items()}
                # Tăng trưởng số tiền và thay đổi tỷ lệ (điểm %) so với năm liền trước.
                movement.update({code: changes(ratios[code], previous['ratios'][code] if previous else result(),
                                               consecutive=consecutive)
                                 for code in section_codes})
                points.append({'year': year, 'run_id': report['run_id'] if report else None,
                               'source_sha256': report['sha256'] if report else None,
                               'source': report['source'] if report else None,
                               'dataset_approved': report.get('dataset_approved', False) if report else False,
                               'metrics': values, 'ratios': ratios, 'changes': movement})
            series.append({'ticker': ticker, 'company_name': next((r.get('company_name') for r in reports if r['ticker'] == ticker), None),
                           'points': points})
        comparisons = []
        if kind == 'comparison':
            for year in years:
                rows = {s['ticker']: next(p for p in s['points'] if p['year'] == year) for s in series}
                items = {}
                for code in [*RULES, *section_codes, *RATIOS]:
                    group = 'metrics' if code in RULES else 'ratios'
                    values = {t: row[group][code] for t, row in rows.items()}
                    available = [number(v['value']) for v in values.values() if v['value'] is not None]
                    ref = values[baseline]
                    items[code] = {'baseline': baseline, 'sample_count': len(available), 'sample_total': len(tickers),
                                   'sample_tickers': [t for t, v in values.items() if v['value'] is not None],
                                   'median': result(median(available)) if available else result(reason='no_available_sample'),
                                   'differences': {t: changes(v, ref) for t, v in values.items()}}
                comparisons.append({'year': year, 'items': items})
    labels = {code: definition[0] for code, definition in DEFINITIONS.items()}
    payload = {'metric_labels': labels, 'formula_version': FORMULA_VERSION, 'mode': mode, 'kind': kind, 'baseline': baseline,
               'years': years, 'series': series, 'comparisons': comparisons,
               'change_formulas': {'delta': 'current - reference', 'growth_percent': '(current - reference) / reference * 100; reference > 0',
                                   'reference': 'previous calendar year for analysis; selected baseline company in same year for comparison'},
               'precision': 'Decimal, 64 significant digits; rounding only for display',
               'evidence_package': 'references_only',
               'limitations': ['Chỉ năm lịch trọn vẹn và BCTC hợp nhất; không ghép số đầu kỳ thành năm đã duyệt.',
                               *(['Trung vị chỉ thuộc nhóm tự chọn, không phải trung vị ngành.'] if kind == 'comparison' else []),
                               'Gói JSON giữ số đầu vào và tham chiếu nguồn; không kèm bản sao chứng từ gốc.']}
    if comparison_group is not None:
        # Giữ danh mục/ghi chú tại thời điểm tính trong gói xuất; đổi cấu hình
        # nhóm sau đó không được đổi ý nghĩa snapshot đã lưu.
        payload['comparison_group'] = {**comparison_group, 'selected_tickers': tickers,
                                       'classification': 'configured_reference_group'}
    if kind == 'comparison':
        from backend.dupont import compare_roe
        payload['roe_comparison'] = compare_roe(reports, mode, years, baseline)
    else:
        from backend.cash_flow_bridge import analyze_cash_flow
        from backend.dupont import analyze_roe
        payload['cash_flow_analysis'] = analyze_cash_flow(reports, mode, years)
        payload['roe_analysis'] = analyze_roe(reports, mode, years)
        # Đưa cùng kết quả ROE/DuPont vào bảng và biểu đồ UC3; không tính lại ở frontend.
        with localcontext() as precision:
            precision.prec = 64
            previous = None
            for point, profile in zip(series[0]['points'], payload['roe_analysis']['profiles']):
                ratios = {'roe': profile['roe'], **profile['factors']}
                point['ratios'].update(ratios)
                for code, cell in ratios.items():
                    point['changes'][code] = changes(cell, previous['ratios'][code] if previous else result(),
                        consecutive=previous is not None and previous['year'] == point['year'] - 1
                                    and previous['run_id'] is not None)
                previous = point
    payload['snapshot_id'] = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return payload
