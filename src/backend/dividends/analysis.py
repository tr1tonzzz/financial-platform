"""UC5: đối chiếu dòng tiền thực chi; không suy DPS hoặc payout từ khoản phân phối gộp."""
import hashlib
import json
from decimal import localcontext

from backend.analytics import analyze_reports, facts, number, result
from backend.financial_derivations import financial_inputs, reconcile, statement_source_kind
from backend.metrics import OUTFLOWS
from .dividend_yield import dividend_yield
from .financial import basic_eps, outflow

FORMULA_VERSION = 'dividend-history-v31-dividend-yield'
# Mapping theo nội dung nghiệp vụ và mã dòng, dùng chung mọi doanh nghiệp.
CALCULATIONS = {
    'cash_after_capex': ('CFO sau chi đầu tư đã chọn', 'cfo - capex', ['cfo', 'capex'], 'VND'),
    'cash_after_distribution': ('CFO sau chi đầu tư và phân phối', 'cfo - capex - distribution', ['cfo', 'capex', 'distribution'], 'VND'),
    'coverage': ('CFO / tổng hai khoản chi', 'cfo / (capex + distribution)', ['cfo', 'capex', 'distribution'], 'multiple'),
    'distribution_coverage': ('Bao phủ phân phối sau chi đầu tư', '(cfo - capex) / distribution',
                              ['cfo', 'capex', 'distribution'], 'multiple'),
}
# Đây là độ phủ năng lực của nguồn đang kết nối, không phải kết luận doanh nghiệp không có sự kiện.
DATA_REQUIREMENTS = [
    {'function': 'F05.1', 'label': 'Cổ tức theo năm lợi nhuận', 'reason': 'missing_dividend_event_ledger',
     'required': ['Thông báo từng đợt có nguồn và revision, trạng thái hủy/sửa', 'DPS tiền mặt, đồng/cổ phiếu và năm lợi nhuận',
                  'Cổ tức cổ phiếu: tỷ lệ từng đợt, năm lợi nhuận, phần lẻ và chứng từ; tách phát hành tăng vốn khác',
                  'Phạm vi các đợt đã công bố; bằng chứng tổng năm được đối chiếu riêng khi có'],
     'consequence': 'Tổng mức công bố không tự chứng minh đủ năm hoặc thu nhập của một cổ phiếu nắm giữ xuyên kỳ; danh sách rỗng không là 0.'},
    {'function': 'F05.2', 'label': 'Đối chiếu chính sách, quyền và thanh toán', 'reason': 'missing_dividend_timeline',
     'required': ['Thông báo quyền và các thông báo sửa/hủy liên kết theo đợt',
                  'Ngày công bố, giao dịch không hưởng quyền, đăng ký cuối cùng, lịch thanh toán và các bản sửa'],
     'consequence': 'Không đồng nhất năm lợi nhuận với năm chi tiền; lịch thanh toán chưa xác nhận tiền thực nhận.'},
    {'function': 'F05.4', 'label': 'Kiểm cơ sở cổ phiếu và so sánh DPS', 'reason': 'missing_share_basis_ledger',
     'required': ['Sự kiện cổ phiếu có tỷ lệ, loại, trạng thái, nguồn và revision',
                  'Mốc hiệu lực cơ sở có bằng chứng, độ phủ khoảng so sánh và basis gốc/đã điều chỉnh'],
     'consequence': 'Chưa điều chỉnh DPS/EPS; quyền mua trả tiền và ESOP không tự là hệ số cổ phiếu miễn phí.'},
    {'function': 'F05.5', 'label': 'Payout theo lợi nhuận phù hợp', 'reason': 'missing_matched_ordinary_distribution',
     'required': ['Khoản phân phối cho cổ đông thường gắn năm lợi nhuận, cùng chủ thể với lợi nhuận',
                  'Lợi nhuận thuộc cổ đông thường sau điều chỉnh phù hợp; hoặc DPS/EPS cùng kỳ và basis'],
     'consequence': 'Không chia khoản chi gộp trong năm cho LNST hợp nhất để gọi là payout; không lấy DPS chia LNST tổng.'},
    {'function': 'F05.3', 'label': 'Dòng tiền sau chi đầu tư và phân phối', 'reason': 'missing_report',
     'required': ['CFO và dòng 21/36 từ cùng BCTC hợp nhất, cùng kỳ và đơn vị',
                  'Quyết định duyệt bộ bảng cho các dòng chi'],
     'consequence': 'Khoản phân phối hợp nhất chưa phải cổ tức cổ đông thường; CFO sau chi đầu tư không là FCFE.'},
]
LIMITATIONS = [
    'Phân tích năm lịch hợp nhất; tiền thực chi theo năm tài chính khác cổ tức thuộc năm lợi nhuận.',
    'CFO hợp nhất không xác nhận tiền có thể chuyển lên công ty mẹ để trả cổ tức.',
    'CFO sau chi đầu tư đã chọn không là FCFE. Dòng 21 có thể rộng hơn CAPEX kinh tế.',
    'Số dư chỉ đối chiếu số học các khoản đã chọn; chưa xác định nguồn tài trợ, khả năng duy trì hay tiền nhà đầu tư thực nhận.',
    'Nguồn hiện tại chưa có ledger thông báo cổ tức/sự kiện cổ phiếu đã chuẩn hóa và duyệt.',
    'JSON giữ đầu vào và tham chiếu nguồn, không kèm bản sao chứng từ; chưa hỗ trợ phân tích tại ngày lịch sử as-of.',
]


def saved_analysis_compatibility(payload):
    """Đánh giá metadata bản lưu mà không tính lại hoặc sửa snapshot lịch sử."""
    unverified = any(y.get('payout_percent', {}).get('value') is not None
                     and (y.get('payout_basis') or {}).get('status') != 'verified'
                     for y in (payload.get('history') or {}).get('years', []))
    return {'requires_recalculation': unverified,
            'reason': 'unverified_saved_payout' if unverified else None}


def cash_calculations(inputs):
    """Chặn riêng từng phép tính, vẫn giữ số dư CFO−chi đầu tư khi khoản phân phối bị thiếu."""
    output = {}
    for code, (label, formula, operands, unit) in CALCULATIONS.items():
        missing = [name for name in operands if inputs[name]['value'] is None]
        conflicts = [name for name in operands if (inputs[name].get('reconciliation') or {}).get('status') == 'different']
        meta = dict(label=label, formula=formula, operands=operands, unit=unit, missing_inputs=missing,
                    conflicting_inputs=conflicts)
        if missing or conflicts:
            output[code] = result(reason='conflicting_calculation_inputs' if conflicts else 'unavailable_operands', **meta)
            continue
        cfo, capex = (number(inputs[name]['value']) for name in ['cfo', 'capex'])
        if code == 'cash_after_capex':
            output[code] = result(cfo - capex, **meta)
            continue
        distribution = number(inputs['distribution']['value'])
        if code == 'distribution_coverage':
            output[code] = (result((cfo - capex) / distribution, **meta) if distribution > 0
                            else result(reason='zero_distribution', status='not_applicable', **meta))
            continue
        total = capex + distribution
        if code == 'coverage' and total == 0:
            output[code] = {**result(reason='zero_selected_outflows', **meta), 'status': 'not_applicable'}
        else:
            output[code] = result(cfo / total if code == 'coverage' else cfo - total, **meta)
    return output



def cash_scenarios(scenarios):
    """F07.1/F07.2: tính lại các phép G02 trên giả định người dùng nhập.

    Chỉ là phép số học trên giả định; không đọc hoặc ghi dữ liệu nguồn, không lưu kết quả.
    Dùng chung CALCULATIONS với số thực tế để kịch bản và lịch sử không lệch công thức.
    """
    with localcontext() as precision:
        precision.prec = 64
        return [{'label': item['label'],
                 'calculations': cash_calculations({code: result(number(item[code])) for code in ['cfo', 'capex', 'distribution']})}
                for item in scenarios]

def cash_sustainability(points):
    """Explain changes in the cash remainder without filling any missing year."""
    residual = 'cash_after_distribution'
    evaluated = [point for point in points if point['calculations'][residual]['value'] is not None]
    lowest = min(evaluated, key=lambda point: number(point['calculations'][residual]['value']), default=None)
    changes_by_year = []
    with localcontext() as precision:
        precision.prec = 64
        for previous, current in zip(points, points[1:]):
            if current['year'] != previous['year'] + 1:
                continue
            before = number(previous['calculations'][residual]['value'])
            after = number(current['calculations'][residual]['value'])
            if before is None or after is None:
                continue
            effects = {code: result(sign * (number(current['inputs'][code]['value']) -
                                           number(previous['inputs'][code]['value'])), unit='VND')
                       for code, sign in [('cfo', 1), ('capex', -1), ('distribution', -1)]}
            changes_by_year.append({'year': current['year'], 'previous_year': previous['year'],
                                    'previous_run_id': previous['run_id'], 'run_id': current['run_id'],
                                    'change': result(after - before, unit='VND'), 'effects': effects})
    return {'lowest_residual_year': lowest['year'] if lowest else None,
            'evaluated_years': [point['year'] for point in evaluated],
            'shortfall_years': [point['year'] for point in evaluated
                                if number(point['calculations'][residual]['value']) < 0],
            'changes': changes_by_year}


def financial_context(report, derived, mode, year):
    """Tái dùng số đã xác minh, không mượn số cuối kỳ năm sau cho năm trước.

    Tiền cuối kỳ chỉ là số dư hợp nhất; nợ phải trả không được đổi nhãn thành
    nợ vay. Các cổng nguồn/duyệt giống phần tính UC5, kể cả chế độ xem thử.
    """
    labels = {'net_income_parent': 'LNST thuộc cổ đông công ty mẹ',
              'cash_equivalents': 'Tiền và tương đương tiền cuối năm'}
    output = {}
    for code, label in labels.items():
        reason = ('missing_report' if report is None else
                  'unsupported_statement_source' if statement_source_kind(report) is None else
                  'rejected' if (report.get('dataset_review') or {}).get('decision') == 'rejected' else None)
        if reason:
            cell = result(reason=reason)
        elif code == 'net_income_parent':
            cell = derived.get(code, result(reason='missing_financial_row'))
        elif year != report['fiscal_year']:
            cell = result(reason='missing_comparative_balance')
        else:
            cell = facts(report, mode)[code]
        output[code] = {**cell, 'label': label, 'unit': 'VND',
                        'run_id': report['run_id'] if report else None,
                        'source_fiscal_year': report['fiscal_year'] if report else None,
                        'source_column_role': ('current' if year == report['fiscal_year'] else 'comparative') if report else None}
    return output


def analyze_dividends(reports, mode='approved', requested_years=None, ledger=None, reference_date=None, *, source_plan=None,
                      reference_price_vnd=None):
    """Tái dùng cổng chọn bản/kỳ và CFO đã duyệt; không ghi ngược hoặc tự duyệt dữ liệu."""
    if ledger is not None and any(r['ticker'] != ledger['payload']['ticker'] for r in reports):
        raise ValueError('BCTC và bộ nguồn cổ tức phải thuộc cùng doanh nghiệp')
    if reports:
        core = analyze_reports(reports, mode=mode, requested_years=requested_years)
    else:
        if ledger is None or mode not in {'approved', 'preview'}:
            raise ValueError('Cần bộ nguồn cổ tức hoặc BCTC hợp lệ để phân tích')
        scope = ledger['payload']
        years = requested_years if requested_years is not None else list(range(scope['start_year'], scope['end_year'] + 1))
        if (not years or len(years) > 20 or years != sorted(set(years))
                or any(type(y) is not int or not 2000 <= y <= 2100 for y in years)):
            raise ValueError('Chọn giai đoạn hợp lệ, tối đa 20 năm')
        # Thiếu BCTC chỉ chặn phần lợi nhuận/dòng tiền, không chặn lịch sử
        # VSDC độc lập. Không dựng BCTC giả hoặc gán số thiếu thành 0.
        core = {'years': years, 'precision': 'Decimal, 64 significant digits; rounding only for display',
                'series': [{'ticker': scope['ticker'], 'company_name': None, 'points': [
                    {'year': y, 'run_id': None, 'source_sha256': None, 'source': None,
                     'dataset_approved': False, 'metrics': {'cfo': result(reason='missing_report')}} for y in years]}]}
    by_run = {r['run_id']: r for r in reports}
    derived_by_run = {r['run_id']: financial_inputs(r, mode) for r in reports}
    def eps_for(report, year=None, derived=None):
        return basic_eps(report, mode, year=year, derived=derived)
    points = []
    with localcontext() as precision:
        precision.prec = 64
        for point in core['series'][0]['points']:
            report = by_run.get(point['run_id'])
            comparative_source = False
            if report is None:
                alternatives = [r for r in reports if r['fiscal_year'] == point['year']+1]
                if len(alternatives) == 1:
                    report = alternatives[0]
                    comparative_source = True
            derived = (financial_inputs(report, mode, year=point['year']) if comparative_source
                       else derived_by_run.get(point['run_id'], {}))
            cfo = point['metrics']['cfo']
            if comparative_source:
                cfo = derived['cfo']
            # CFO, EPS và các khoản chi phải dùng cùng hợp đồng xác minh nguồn.
            # Nhãn PDF đơn lẻ chưa đủ: guard chung kiểm cả pipeline và độ phủ OCR.
            if report and statement_source_kind(report) is None:
                cfo = result(reason='unsupported_statement_source')
            if derived:
                alternative = derived['cfo']
                calculation = alternative if alternative.get('value_origin') == 'calculated' else alternative.get('calculation')
                if (cfo['value'] is None and cfo.get('reason') in {
                        'missing_metric', 'missing_value', 'missing_or_ambiguous_row', 'missing_or_invalid_current_value'}
                        and alternative.get('value_origin') == 'calculated' and alternative['value'] is not None):
                    cfo = {**alternative, 'reported_metric': cfo}
                elif calculation:
                    cfo = {**cfo, 'calculation': calculation, 'reconciliation': reconcile(cfo, calculation)}
            inputs = {'cfo': {**cfo, 'label': 'Dòng tiền kinh doanh', 'unit': 'VND'}}
            for code, rule in OUTFLOWS.items():
                inputs[code] = outflow(report, code, mode, year=point['year']) if report else result(reason='missing_report', label=rule['label'], unit='VND')
            calculations = cash_calculations(inputs)
            residual = number(calculations['cash_after_distribution']['value'])
            interpretation = None if residual is None else (
                'CFO của kỳ chưa bao phủ hai khoản chi đã chọn.' if residual < 0 else
                'CFO bao phủ hai khoản chi đã chọn về mặt số học trong kỳ.')
            identity = {k: point[k] for k in ['year', 'run_id', 'source_sha256', 'source', 'dataset_approved']}
            if comparative_source:
                identity.update(run_id=report['run_id'], source_sha256=report['sha256'],
                                source=report.get('source'), dataset_approved=report.get('dataset_approved', False))
            points.append(identity | {
                'source_fiscal_year': report['fiscal_year'] if report else None,
                'source_column_role': 'comparative' if comparative_source else 'current' if report else None,
                'inputs': inputs, 'calculations': calculations, 'interpretation': interpretation,
                'financial_context': financial_context(report, derived, mode, point['year']),
                'financial_inputs': derived,
                'dataset_review_revision': (report.get('dataset_review') or {}).get('id') if report else None,
            })
    series = core['series'][0]
    payload = {'kind': 'dividend', 'mode': mode, 'formula_version': FORMULA_VERSION,
               'ticker': series['ticker'], 'company_name': series['company_name'], 'years': core['years'],
               'points': points, 'data_requirements': DATA_REQUIREMENTS, 'limitations': LIMITATIONS,
               'precision': core['precision'], 'evidence_package': 'references_only'}
    payload['cash_sustainability'] = cash_sustainability(points)
    if reports:
        from backend.cash_flow_bridge import analyze_cash_flow
        payload['selected_year_cash_flow'] = analyze_cash_flow(
            reports, mode, core['years'], source_run_ids={point['year']: point['run_id'] for point in points})
    if source_plan is not None:
        payload['financial_source_plan'] = source_plan
    from .history import analyze_history
    earnings = {r['fiscal_year']: eps_for(r, derived=derived_by_run[r['run_id']]) for r in reports}
    # Chỉ đối chiếu cột so sánh từ bản người dùng đã chọn, không tự chọn bản
    # mới hơn hoặc thay EPS năm gốc bằng số so sánh có thể đã hồi tố.
    for report in reports:
        year = report['fiscal_year'] - 1
        if year in earnings:
            comparative = eps_for(report, year=year)
            original = earnings[year]
            annual_support = any(c.get('period_consistency') == 'matched'
                                 for cell in [comparative, *comparative['financial_inputs'].values()]
                                 for c in (cell.get('evidence') or {}).get('columns', []))
            if original.get('reason') == 'inconsistent_statement_period' and annual_support:
                # Chỉ thay đầu vào phân tích khi cột năm gốc đã bị loại bằng
                # bằng chứng lệch kỳ, và cột so sánh đã khớp LNTT năm. Không
                # thay một số năm hợp lệ chỉ vì bản mới hơn có số khác.
                comparative['excluded_original'] = original
                comparative['warnings'] = list(dict.fromkeys([
                    *comparative.get('warnings', []), 'comparative_eps_source', 'original_income_period_mismatch']))
                earnings[year] = comparative
                continue
            status = ('unavailable' if original['value'] is None or comparative['value'] is None else
                      'matched' if number(original['value']) == number(comparative['value']) else 'different')
            original['comparative_check'] = {'status': status, 'comparative': comparative}
            restatement = (comparative.get('evidence') or {}).get('restatement_disclosures', [])
            original['version_context'] = {
                'status': 'restatement_disclosed' if status == 'different' and restatement else
                          'unexplained_difference' if status == 'different' else 'matched' if status == 'matched' else 'unavailable',
                'original_run_id': original.get('run_id'), 'comparative_run_id': comparative.get('run_id'),
                'restatement_disclosures': restatement,
            }
            # Hai ô EPS có thể cùng ghi 0 trong khi lợi nhuận của cùng năm
            # khác nhau giữa hai báo cáo. Đối chiếu cả đầu vào, không chỉ EPS.
            conflicts = []
            for code in ['net_income_total', 'net_income_parent', 'net_income_noncontrolling',
                         'eps_earnings', 'eps_total_deductions', 'weighted_average_ordinary_shares']:
                cell = original['financial_inputs'][code]
                other = comparative['financial_inputs'][code]
                check = reconcile(cell, other)
                cell['comparative_check'] = {**check, 'comparative': other}
                if check['status'] == 'different':
                    conflicts.append(code)
            original['input_version_conflicts'] = conflicts
        elif year in core['years']:
            # Đây là một ô EPS được SSC công bố cho chính năm cần xem,
            # không dựng BCTC năm gốc hay điền các chỉ tiêu/dòng tiền khác.
            # Bản năm gốc nếu đã chọn luôn được giữ, kể cả ô 0 hoặc thiếu.
            comparative = eps_for(report, year=year)
            if (comparative.get('evidence') or {}).get('columns') or comparative.get('value_origin') == 'calculated':
                comparative['warnings'] = list(dict.fromkeys([
                    *comparative.get('warnings', []), 'comparative_eps_source']))
                earnings[year] = comparative
    # EPS chỉ dùng bảng được chọn hoặc cột so sánh đã được kiểm kỳ.
    # Tái dùng lợi nhuận từ chính đầu vào đó khi bảng chính thiếu/lệch kỳ;
    # không vượt cổng chưa duyệt, xung đột hay thay số hợp lệ đang có.
    for point in points:
        original = point['financial_context']['net_income_parent']
        candidate = (earnings.get(point['year'], {}).get('financial_inputs') or {}).get('net_income_parent', {})
        if (original['value'] is None and original.get('reason') in {
                'missing_financial_row', 'empty_financial_cell', 'inconsistent_statement_period'}
                and candidate.get('value') is not None and candidate.get('fiscal_year') == point['year']):
            point['financial_context']['net_income_parent'] = {
                **candidate, 'primary_input': original,
                'label': original['label'], 'unit': 'VND', 'source_selection': 'selected_eps_financial_inputs'}
    payload['history'] = analyze_history(ledger, core['years'], mode, earnings, reference=reference_date)
    payload['dividend_yield'] = dividend_yield(payload['history'], reference_price_vnd, reference_date, mode)
    if ledger is not None:
        payload['limitations'] = [line for line in LIMITATIONS if 'chưa có ledger' not in line]
    payload['data_requirements'] = dividend_requirements(payload['history'], core['years'], points)
    payload['snapshot_id'] = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return payload


def dividend_requirements(history, years, cash_points=None):
    """Giải thích từ kết quả từng năm; phân biệt phần đã có với phần nguồn chưa hỗ trợ.

    Giữ nguyên cổng tính toán/duyệt. Thông báo đã thu chỉ chứng minh có nguồn,
    không chứng minh đầy đủ nghĩa vụ cả năm hoặc tiền thực nhận.
    """
    columns = {'F05.1': 'known_dps', 'F05.4': 'reference_dps', 'F05.5': 'payout_percent'}
    requirements = []
    for item in DATA_REQUIREMENTS:
        blockers, facts = [], []
        available_years = []
        notices = []
        source_checks = []
        rights = history.get('rights_index')
        if rights and item['function'] in {'F05.1', 'F05.2'}:
            facts.append(f"Đã đọc danh mục thực hiện quyền VSDC: {rights['pages_visited']}/{rights['expected_pages']} trang, {rights['record_count']} quyền. Ngày quyền không thay ngày công bố hoặc năm lợi nhuận.")
            if rights['additional_notice_ids']:
                facts.append('Tìm thêm thông báo từ danh mục quyền: ' + ', '.join(rights['additional_notice_ids']) + '.')
            if rights['mismatches']:
                source_checks.append({'field': 'rights_index_dates', 'status': 'conflicting',
                    'reason': 'rights_index_record_date_mismatch',
                    'present_notice_ids': [r['notice_id'] for r in rights['mismatches']], 'missing_notice_ids': []})
        if item['function'] == 'F05.3':
            for year in years:
                point = next((p for p in (cash_points or []) if p['year'] == year), None)
                if point is None:
                    blockers.append({'year': year, 'reason': 'missing_report'})
                    continue
                missing = [v['reason'] or 'unavailable_operands' for v in point['inputs'].values() if v['value'] is None]
                missing.extend(v['reason'] for v in point['calculations'].values() if v.get('reason') == 'conflicting_calculation_inputs')
                blockers.extend({'year': year, 'reason': reason} for reason in sorted(set(missing)))
                if not missing:
                    available_years.append(year)
            if available_years:
                facts.append('Đủ ba đầu vào dòng tiền cho năm: ' + ', '.join(map(str, available_years)) + '.')
            facts.append('Tổng hai khoản chi bằng 0: tỷ số không áp dụng, không tự gán bằng 0.')
        elif not history['collection']:
            blockers = [{'year': None, 'reason': 'missing_dividend_event_ledger'}]
        elif item['function'] == 'F05.2':
            # Chỉ xét thông báo tiền mặt liên quan kỳ chọn, giữ các đợt chưa rõ năm để đối chiếu.
            notices = [n for n in history['timeline']
                       if n['kind'] in {'cash_dividend', 'mixed'} and n.get('effective_status') != 'canceled'
                       and (not n['components'] or any(c['profit_year'] in years for c in n['components']))]
            facts.extend([f"Đã thu {len(notices)} thông báo cổ tức tiền mặt liên quan giai đoạn chọn.",
                          'Lịch thanh toán thông báo chưa xác nhận tiền đã thực trả.'])
            if not notices:
                zero_years = [r['year'] for r in history['years'] if r.get('no_cash_policy') and r.get('coverage_confirmed')]
                if history['years'] and set(zero_years) == set(years):
                    available_years = zero_years
                    facts.append('Các năm đang xem đã có chứng từ xác nhận không chia tiền mặt; không có lịch quyền hoặc thanh toán tiền mặt để hiển thị.')
                else:
                    blockers.append({'year': None, 'reason': 'no_cash_notice_not_zero'})
            else:
                if any(not n.get('record_date') for n in notices):
                    blockers.append({'year': None, 'reason': 'missing_record_date'})
                if any(not n.get('scheduled_payment_date') for n in notices):
                    blockers.append({'year': None, 'reason': 'missing_payment_schedule'})
                review = history['collection'].get('review')
                if not review or review['decision'] != 'approved' or any(n.get('review_status') != 'approved' for n in notices):
                    blockers.append({'year': None, 'reason': 'rejected' if review and review['decision'] == 'rejected' else 'dividend_source_not_approved'})
            source_checks.extend(timeline_source_checks(history, notices))
            for check in source_checks:
                if check['status'] == 'missing' and check.get('required', True):
                    blockers.append({'year': None, 'reason': check['reason']})
        else:
            for row in history['years']:
                cell = row[columns[item['function']]]
                if cell['value'] is None:
                    # Nêu nguyên nhân đầu vào chính và mọi mâu thuẫn nguồn đã
                    # biết. Không nhân thêm lỗi cơ sở EPS chỉ vì ô EPS đang
                    # thiếu/chưa duyệt khiến bằng chứng đầu vào chưa tồn tại.
                    reasons = list(dict.fromkeys([cell.get('reason') or 'unavailable_operands',
                        *(reason for reason in cell.get('blockers', []) if reason in {
                            'conflicting_eps_versions', 'conflicting_eps_inputs_versions', 'conflicting_eps_input_values', 'conflicting_calculated_eps',
                            'eps_source_after_cutoff', 'missing_eps_publication_date'})]))
                    for reason in reasons:
                        if reason == 'not_approved':
                            review = history['collection'].get('review')
                            if not review or review['decision'] != 'approved':
                                reason = 'dividend_source_not_approved'
                            elif item['function'] == 'F05.5' and row['basic_eps'].get('reason') == 'not_approved':
                                reason = 'eps_not_approved'
                        blocker = {'year': row['year'], 'reason': reason}
                        if blocker not in blockers:
                            blockers.append(blocker)
                else:
                    available_years.append(row['year'])
            if item['function'] == 'F05.1':
                stock_years = [r['year'] for r in history['years'] if any(
                    i['ratio_percent']['value'] is not None for i in r.get('stock_dividends', {}).get('items', []))]
                if stock_years:
                    facts.append('Đã trích cổ tức cổ phiếu theo từng đợt cho năm lợi nhuận: ' + ', '.join(map(str, stock_years)) +
                                 '. Không cộng các đợt thành tỷ lệ năm hoặc quy thành tiền mặt.')
            if item['function'] == 'F05.5':
                eps_years = [r['year'] for r in history['years'] if r['basic_eps']['value'] is not None]
                if eps_years:
                    facts.append('Đã đọc EPS từ báo cáo tài chính cho năm: ' + ', '.join(map(str, eps_years)) + '.')
                if any(r.get('payout_basis', {}).get('reason') == 'eps_basis_requires_event_reconciliation'
                       for r in history['years']):
                    source_checks.append({'field': 'eps_share_basis', 'status': 'unsupported',
                                          'reason': 'eps_basis_requires_event_reconciliation',
                                          'present_notice_ids': [], 'missing_notice_ids': []})
            if available_years:
                facts.append('Tính được cho năm: ' + ', '.join(map(str, available_years)) + '.')
                partial_years = [r['year'] for r in history['years'] if r['year'] in available_years
                                 and r.get('calculation_scope') == 'announced_installments']
                if partial_years:
                    facts.append('Theo các đợt đã công bố, chưa xác nhận tổng cuối cùng cả năm: ' +
                                 ', '.join(map(str, partial_years)) + '.')
            if not history['years']:
                blockers.append({'year': None, 'reason': 'missing_report'})
        has_partial_data = bool(available_years or notices or (item['function'] == 'F05.3' and
                                any(v['value'] is not None for p in (cash_points or []) for v in p['calculations'].values())) or (item['function'] == 'F05.5' and
                                any(r['basic_eps']['value'] is not None for r in history['years'])) or (item['function'] in {'F05.1', 'F05.4'} and
                                any(r['known_dps']['value'] is not None for r in history['years'])) or
                                (item['function'] == 'F05.1' and any(
                                    i['ratio_percent']['value'] is not None for r in history['years']
                                    for i in r.get('stock_dividends', {}).get('items', []))))
        incomplete = bool(blockers or any(c['status'] not in {'available', 'not_applicable'} and c.get('required', True)
                                         for c in source_checks))
        status = 'available' if not incomplete else 'partial' if has_partial_data else 'unavailable'
        requirements.append({**item, 'status': status, 'available_years': available_years,
                             'blockers': blockers, 'facts': facts, 'source_checks': source_checks,
                             'reason': blockers[0]['reason'] if blockers else None})
    return requirements


def timeline_source_checks(history, notices):
    """Phân biệt thiếu giá trị với chưa hỗ trợ/chưa rõ khả năng bộ nguồn.

    Bộ nguồn cũ không có metadata phải trả unknown, không suy từ parser hiện tại.
    Một giá trị chỉ được coi là có nguồn khi có tham chiếu URL và hash; chính sách
    còn phải có chứng từ riêng. Đây là độ hiện diện, không thay quyết định duyệt.
    """
    from datetime import date
    capabilities = history.get('source_capabilities') or {}
    fields = capabilities.get('fields', {}) if capabilities.get('schema_version') == 1 else {}
    references = {(r['url'], r['sha256']) for r in history.get('source_references', [])}
    selected_years = {row['year'] for row in history.get('years', [])}
    if (not notices and history.get('years') and all(
            row.get('no_cash_policy') and row.get('coverage_confirmed') and
            ((row['no_cash_policy'].get('source') or {}).get('url'),
             (row['no_cash_policy'].get('source') or {}).get('sha256')) in references
            for row in history['years'])):
        return [{'field': field, 'status': status, 'reason': None, 'present_notice_ids': [], 'missing_notice_ids': []}
                for field, status in [('ex_date', 'not_applicable'), ('policy_document', 'available')]]
    checks = []
    for field, reason in [('ex_date', 'ex_dividend'), ('policy_document', 'annual_policy')]:
        supported = fields.get(field)
        def has_source(notice):
            source = notice.get('source') or {}
            if (source.get('url'), source.get('sha256')) not in references:
                return False
            value = notice.get(field)
            if field == 'ex_date':
                if ((history.get('data_source_policy') or {}).get('mode') == 'fixed_field_sources'
                        and not notice.get('ex_date_source')):
                    return False
                if notice.get('ex_date_source'):
                    from backend.extraction.market_events import has_market_date_source
                    if not has_market_date_source(notice, references):
                        return False
                try:
                    return date.fromisoformat(value).isoformat() == value
                except (TypeError, ValueError):
                    return False
            components = [c for c in notice['components'] if not selected_years or c['profit_year'] in selected_years]
            if components:
                confirmed = {row['year'] for row in history.get('years', []) if row.get('annual_confirmation')
                             and ((row['annual_confirmation'].get('source') or {}).get('url'),
                                  (row['annual_confirmation'].get('source') or {}).get('sha256')) in references}
                if all(c['profit_year'] in confirmed for c in components):
                    return True
            if not isinstance(value, dict):
                return False
            # Chỉ chấp nhận chứng từ đã liên kết đợt, không nhận cờ true hoặc URL rời.
            return bool((value.get('url'), value.get('sha256')) in references
                        and components and value.get('profit_years')
                        and all(c['profit_year'] in value['profit_years'] for c in components))
        present = [n['notice_id'] for n in notices if has_source(n)]
        absent = [n['notice_id'] for n in notices if n['notice_id'] not in present]
        if notices and not absent:
            status, code = 'available', None
        elif field == 'policy_document' and (history.get('supplementary_disclosures') or {}).get('documents'):
            status, code = 'manual_review_required', 'policy_terms_require_manual_review'
        elif supported is False:
            status, code = 'unsupported', f'unsupported_{reason}_collection'
        elif supported is True and notices:
            status, code = 'missing', f'missing_{reason}_source'
        else:
            status, code = 'unknown', f'unknown_{reason}_coverage'
        checks.append({'field': field, 'status': status, 'reason': code,
                       'required': field != 'policy_document',
                       'present_notice_ids': present, 'missing_notice_ids': absent})
    return checks


