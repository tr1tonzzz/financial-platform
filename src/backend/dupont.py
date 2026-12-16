"""UC3/UC4: ROE hợp nhất và đóng góp chênh lệch bằng DuPont ba yếu tố.

Tất cả ô lấy từ cùng bản SSC đã chọn. Số đầu kỳ chỉ dùng làm bình quân
trong năm của bản đó, không biến thành một báo cáo năm trước đã duyệt.
"""
from decimal import Decimal, localcontext
from fractions import Fraction
from itertools import permutations

from backend.analytics import result
from backend.extraction.parser import RULES
from backend.financial_derivations import FACTS, read_fact, statement_source_kind
from backend.metrics import DEFINITIONS
from backend.profitability import LINES

FORMULA_VERSION = 'dupont-v2-consolidated-total-shapley'
FACT_DEFINITIONS = {
    'net_revenue': LINES['net_revenue'],
    'net_income_total': FACTS['net_income_total'],
    **{code: (DEFINITIONS[code][0], RULES[code][0], RULES[code][1], 'VND', RULES[code][2])
       for code in ['total_assets', 'total_equity']},
}
INPUTS = {
    'revenue': ('Doanh thu thuần trong năm', 'net_revenue', 0),
    'profit': ('LNST hợp nhất trong năm', 'net_income_total', 0),
    'assets_open': ('Tổng tài sản đầu năm', 'total_assets', -1),
    'assets_close': ('Tổng tài sản cuối năm', 'total_assets', 0),
    'equity_open': ('Vốn chủ sở hữu hợp nhất đầu năm', 'total_equity', -1),
    'equity_close': ('Vốn chủ sở hữu hợp nhất cuối năm', 'total_equity', 0),
}
FACTORS = {
    'net_margin': ('Biên lợi nhuận ròng', 'percent', 'profit / revenue * 100'),
    'asset_turnover': ('Vòng quay tài sản', 'multiple', 'revenue / average_assets'),
    'equity_multiplier': ('Hệ số tài sản / vốn chủ sở hữu', 'multiple', 'average_assets / average_equity'),
}
LIMITATIONS = [
    'ROE dùng LNST toàn bộ doanh nghiệp và vốn hợp nhất, bao gồm lợi ích không kiểm soát.',
    'Hệ số tài sản/vốn chủ sở hữu không phải tỷ lệ nợ vay.',
    'Đóng góp là phân rã theo đẳng thức DuPont, chưa chứng minh nguyên nhân kinh tế.',
    'Tài sản và vốn đầu–cuối kỳ phải dương; doanh thu phải dương. Lỗ và LNST 0 vẫn được giữ.',
    'Số đầu kỳ cùng báo cáo chỉ dùng cho bình quân; không xác nhận riêng năm trước.',
    'Nếu báo cáo RDP thiếu cột đầu năm, dùng số cuối năm của bản năm trước đã duyệt và được chọn.',
]


def _metadata():
    return {'formula_version': FORMULA_VERSION,
            'income_scope': 'consolidated_total_income_and_equity',
            'roe_formula': 'net_margin * asset_turnover * equity_multiplier',
            'precision': 'Exact rational arithmetic; Decimal 64 significant digits in JSON; rounding only for display',
            'factors': [{'code': code, 'label': label, 'unit': unit, 'formula': formula}
                        for code, (label, unit, formula) in FACTORS.items()],
            'limitations': list(LIMITATIONS)}


def _decimal(value):
    """Chỉ làm tròn lúc xuất Decimal; phân bổ và kiểm đẳng thức dùng phân số chính xác."""
    with localcontext() as context:
        context.prec = 64
        return Decimal(value.numerator) / Decimal(value.denominator)


def _computed(label, operands, formula, unit, *, value=None, reason=None):
    approved = all(v.get('review_status') == 'approved' for v in operands.values())
    return result(_decimal(value) if value is not None else None, reason,
                  status='unavailable' if value is None else 'available' if approved else 'preview', label=label, formula=formula,
                  operands=list(operands), operand_labels={code: cell['label'] for code, cell in operands.items()},
                  unit=unit, value_origin='calculated',
                  review_status='approved' if approved else 'source_unreviewed')


def _average(inputs, prefix, label):
    keys = [prefix + '_open', prefix + '_close']
    operands = {key: inputs[key] for key in keys}
    missing = next((v.get('reason') or 'missing_value' for v in operands.values() if v['value'] is None), None)
    values = [Fraction(v['value']) for v in operands.values()] if not missing else []
    reason = missing or ('nonpositive_' + prefix if any(v <= 0 for v in values) else None)
    average = sum(values) / 2 if reason is None else None
    return _computed(label, operands, f'({keys[0]} + {keys[1]}) / 2', 'VND', value=average, reason=reason), average


def _ratio(label, top, bottom, formula, unit, *, invalid=None):
    operands = {**top, **bottom}
    reason = next((v.get('reason') or 'missing_value' for v in operands.values() if v['value'] is None), None)
    numerator = Fraction(next(iter(top.values()))['value']) if not reason else None
    denominator = Fraction(next(iter(bottom.values()))['value']) if not reason else None
    if reason is None and denominator <= 0:
        reason = invalid or 'nonpositive_denominator'
    value = numerator / denominator if reason is None else None
    return _computed(label, operands, formula, unit,
                     value=value * (100 if unit == 'percent' else 1) if value is not None else None,
                     reason=reason), value


def _profile(report, mode, ticker, year, previous=None):
    inputs = {}
    for key, (label, code, offset) in INPUTS.items():
        if report is None:
            cell = result(reason='missing_report', unit='VND')
        elif statement_source_kind(report) != 'ssc_table':
            cell = result(reason='unsupported_statement_source', unit='VND')
        else:
            cell = read_fact(report, code, mode, year + offset, definition=FACT_DEFINITIONS[code])
        inputs[key] = {**cell, 'label': label}
    opening_reconciliation = {}
    is_rdp = report is not None and report.get('pipeline') == 'rdp_json_statements_v1'
    previous_approved = previous and previous.get('dataset_approved') is True and statement_source_kind(previous) == 'ssc_table'
    if is_rdp and previous_approved:
        has_comparative = any(c.get('column_role') == 'comparative' for t in report.get('statements', [])
                              if t['statement_type'] == 'balance_sheet' for c in t['columns'])
        for key, (label, code, offset) in INPUTS.items():
            if offset != -1:
                continue
            prior = read_fact(previous, code, 'approved', year - 1, definition=FACT_DEFINITIONS[code])
            if not has_comparative:
                inputs[key] = {**prior, 'label': label, 'opening_basis': 'previous_approved_report'}
            elif inputs[key]['value'] is not None and prior['value'] is not None:
                current_value = Fraction(inputs[key]['value'])
                prior_value = Fraction(prior['value'])
                if current_value != prior_value:
                    opening_reconciliation[key] = {
                        'label': label, 'previous': prior,
                        'difference': result(_decimal(current_value - prior_value), unit='VND')}
    assets, _ = _average(inputs, 'assets', 'Tài sản bình quân đầu–cuối năm')
    equity, _ = _average(inputs, 'equity', 'Vốn chủ sở hữu bình quân đầu–cuối năm')
    factors, exact = {}, {}
    pairs = {
        'net_margin': ({'profit': inputs['profit']}, {'revenue': inputs['revenue']}),
        'asset_turnover': ({'revenue': inputs['revenue']}, {'average_assets': assets}),
        'equity_multiplier': ({'average_assets': assets}, {'average_equity': equity}),
    }
    for code, (label, unit, formula) in FACTORS.items():
        factors[code], exact[code] = _ratio(label, *pairs[code], formula, unit,
                                          invalid='nonpositive_revenue' if code == 'net_margin' else None)
    roe, _ = _ratio('ROE hợp nhất', {'profit': inputs['profit']}, {'average_equity': equity},
                    'profit / average_equity * 100', 'percent')
    blockers = [{'input': key, 'label': cell['label'], 'reason': cell.get('reason') or 'missing_value'}
                for key, cell in {**inputs, 'average_assets': assets, 'average_equity': equity, **factors}.items()
                if cell['value'] is None]
    status = 'unavailable' if blockers else 'available' if all(
        cell.get('review_status') == 'approved' for cell in inputs.values()) else 'preview'
    return {'ticker': ticker, 'year': year, 'run_id': report['run_id'] if report else None,
            'source_sha256': report['sha256'] if report else None, 'status': status,
            'inputs': inputs, 'opening_reconciliation': opening_reconciliation,
            'averages': {'average_assets': assets, 'average_equity': equity},
            'factors': factors, 'roe': roe, 'blockers': blockers}, exact


def _product(values):
    product = Fraction(1)
    for value in values.values():
        product *= value
    return product


def shapley_contributions(baseline, target):
    """Trung bình sáu thứ tự thay thế; tương tác chia đối xứng, kể cả lỗ hoặc LNST 0."""
    effects = {code: Fraction(0) for code in FACTORS}
    orders = list(permutations(FACTORS))
    for order in orders:
        current = dict(baseline)
        before = _product(current)
        for code in order:
            current[code] = target[code]
            after = _product(current)
            effects[code] += (after - before) / len(orders)
            before = after
    if sum(effects.values()) != _product(target) - _product(baseline):
        raise ArithmeticError('Phân rã ROE không khớp chênh lệch')
    return effects


def analyze_roe(reports, mode, years):
    """ROE từng năm dùng cùng bộ đọc và công thức với so sánh doanh nghiệp.

    Năm thiếu báo cáo vẫn giữ điểm trống; số đầu kỳ của báo cáo năm sau
    chỉ dùng tính bình quân, không được lấp vào chuỗi năm bị thiếu.
    """
    ticker = reports[0]['ticker']
    by_year = {report['fiscal_year']: report for report in reports}
    return {**_metadata(), 'method': 'three_factor_dupont_annual', 'ticker': ticker,
            'profiles': [_profile(by_year.get(year), mode, ticker, year, by_year.get(year - 1))[0] for year in years]}


def compare_roe(reports, mode, years, baseline):
    """Từng doanh nghiệp đối chiếu mốc trong cùng năm, không dùng trung vị làm đầu vào giả."""
    tickers = sorted({r['ticker'] for r in reports})
    by_key = {(r['ticker'], r['fiscal_year']): r for r in reports}
    periods = []
    for year in years:
        profiles, exact = {}, {}
        for ticker in tickers:
            profiles[ticker], exact[ticker] = _profile(by_key.get((ticker, year)), mode, ticker, year,
                                                     by_key.get((ticker, year - 1)))
        base = profiles[baseline]
        comparisons = []
        for ticker in tickers:
            if ticker == baseline:
                continue
            target = profiles[ticker]
            blocked = base['status'] == 'unavailable' or target['status'] == 'unavailable'
            effects = shapley_contributions(exact[baseline], exact[ticker]) if not blocked else {}
            delta = (_product(exact[ticker]) - _product(exact[baseline])) * 100 if not blocked else None
            comparisons.append({
                'ticker': ticker, 'baseline': baseline,
                'status': 'unavailable' if blocked else 'available' if base['status'] == target['status'] == 'available' else 'preview',
                'difference': result(_decimal(delta) if delta is not None else None,
                                     'incomplete_dupont_inputs' if blocked else None, unit='percentage_points'),
                'contributions': {code: result(_decimal(effects[code] * 100) if not blocked else None,
                                              'incomplete_dupont_inputs' if blocked else None,
                                              label=label, unit='percentage_points')
                                  for code, (label, _, _) in FACTORS.items()},
                'reconciliation': {'status': 'unavailable' if blocked else 'matched',
                                   'exact_residual': None if blocked else '0'},
            })
        periods.append({'year': year, 'profiles': list(profiles.values()), 'comparisons': comparisons})
    return {**_metadata(), 'method': 'shapley_three_factors', 'substitution_orders': 6,
            'periods': periods,
            'limitations': [*LIMITATIONS,
                            'Các đóng góp được chia đều tương tác qua sáu thứ tự thay thế; không làm tròn khi phân bổ.']}
