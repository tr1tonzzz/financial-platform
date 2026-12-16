"""Hàng đợi đối chiếu UC1, suy từ nguồn/decision hiện hành; không tự sửa hoặc tự duyệt số.

Một mục giữ nguyên ID theo run và phép kiểm. Chạy lại chỉ giải quyết lỗi tác vụ;
việc dữ liệu đã đúng hay chưa luôn do các phép kiểm trên bản dữ liệu quyết định.
"""
from decimal import localcontext
from copy import deepcopy

from backend.extraction.parser import RULES
from backend.extraction.statements import BALANCE_RELATIONS, balance_checks, annual_period_checks
from backend.financial_derivations import statement_source_kind
from backend.collection.models import INCOMPLETE_SOURCE_STATUSES

REASONS = {
    'missing_or_ambiguous_row': 'Không tìm được duy nhất một dòng phù hợp',
    'missing_or_ambiguous_current_column': 'Không xác định được duy nhất cột kỳ hiện tại',
    'unverified_report_context': 'Ngữ cảnh doanh nghiệp/kỳ báo cáo chưa được xác minh',
    'inconsistent_statement_period': 'Số liệu giữa các bảng không khớp cùng kỳ',
    'conflicting_current_columns': 'Các cột kỳ hiện tại chứa số mâu thuẫn',
    'invalid_normalized_monetary_value': 'Không chuẩn hóa được số tiền theo đơn vị nguồn',
    'missing_or_invalid_current_value': 'Cột kỳ hiện tại trống hoặc chứa giá trị không hợp lệ',
    'unknown_unit': 'Chưa xác định được đơn vị nguồn',
    'missing_financial_row': 'Thiếu dòng đầu vào của phép tính',
    'ambiguous_financial_row': 'Có nhiều dòng đầu vào cùng mã, chưa phân biệt được',
    'empty_financial_cell': 'Ô đầu vào đang trống; không coi là số 0',
    'invalid_financial_cell': 'Giá trị ô đầu vào không hợp lệ',
    'unresolved_line_definition': 'Mã và tên dòng chưa khớp định nghĩa',
    'unmapped_operating_line': 'Có dòng kinh doanh chưa được ánh xạ vào cầu nối',
    'not_stored': 'Chưa lưu được chỉ tiêu',
}


def source_targets(report, statement_key, codes=(), column=None):
    """Vị trí lấy từ bảng đã lưu, giữ tất cả dòng trùng mã để người vận hành phân biệt."""
    result = []
    for table in report.get('statements', []):
        if table['key'] != statement_key:
            continue
        for line in table['lines']:
            if codes and line['code'] not in codes:
                continue
            for index, context in enumerate(table['columns']):
                if column is not None and index != column:
                    continue
                raw = line['cells'][index] if index < len(line['cells']) else ''
                used = (line.get('reviewed_cells') or line['cells']) if report.get('dataset_approved') else line['cells']
                result.append({'statement_key': table['key'], 'row_position': line['position'],
                    'column_position': index, 'row_code': line['code'], 'row_label': line['label'],
                    'column_label': context['label'], 'raw_value': raw,
                    'used_value': used[index] if index < len(used) else '',
                    'unit': (table['metadata'].get('unit_evidence') or {}).get('unit')})
    return result


def report_issues(report):
    items = []
    base = {k: report.get(k) for k in ['run_id', 'ticker', 'fiscal_year', 'pipeline', 'created_at', 'sha256']}

    def add(key, category, title, detail, targets=(), resolved=False, metric_code=None, review_target=None):
        items.append({**base, 'id': f'report:{report["run_id"]}:{key}', 'category': category,
                      'title': title, 'detail': detail, 'targets': list(targets), 'metric_code': metric_code,
                      'status': 'resolved' if resolved else 'open', 'job': None,
                      'review_target': review_target,
                      'resolution': 'Đã kiểm tra lại theo số và quyết định hiện hành.' if resolved else None})

    for metric in report.get('metrics', []):
        proof = (metric.get('evidence') or {}).get('evidence') or {}
        reason = metric.get('analysis_reason') or metric.get('reason')
        invalid = metric.get('value') is None or reason or metric.get('review_status') == 'rejected'
        if not invalid:
            continue
        # Lý do máy trích vẫn được giữ sau sửa; chỉ coi đã xử lý khi có số được duyệt và đủ chứng từ.
        resolved = (metric.get('value') is not None and metric.get('review_status') == 'approved'
                    and bool(proof) and not metric.get('analysis_reason')
                    and metric.get('reason') != 'unverified_report_context')
        targets = source_targets(report, proof.get('statement_key'), [proof.get('row_code')]) if proof else []
        if not targets:
            kind, code, _ = RULES.get(metric['metric_code'], (None, None, None))
            targets = [target for table in report.get('statements', [])
                       if table['metadata'].get('applicable') is not False
                       and (table['statement_type'] == kind or (kind == 'cash_flow_statement' and table['statement_type'].startswith('cash_flow_')))
                       for target in source_targets(report, table['key'], [code])]
        add('metric:' + metric['metric_code'], 'normalization', metric['label'],
            REASONS.get(reason, reason or ('Chỉ tiêu đã bị từ chối; cần kiểm tra căn cứ nguồn.'
                        if metric.get('review_status') == 'rejected' else 'Thiếu giá trị chuẩn hóa.')),
            targets, resolved, metric['metric_code'])

    for table in report.get('statements', []):
        if table['metadata'].get('applicable') is False:
            continue
        if not table['metadata'].get('unit_evidence'):
            add(f'unit:{table["key"]}', 'normalization', f'{table["key"]}: chưa xác định đơn vị',
                'Không tự quy đổi hoặc điền số. Kiểm tra khai báo đơn vị và chạy lại chuẩn hóa.')
        for line in table['lines']:
            if line.get('label_match') == 'approximate_requires_review':
                add(f'label:{table["key"]}:{line["position"]}', 'normalization', 'Tên dòng chỉ gần khớp',
                    line['label'], source_targets(report, table['key'], [line['code']]), report.get('dataset_approved', False))
        if table['statement_type'] != 'balance_sheet':
            continue
        def checks(reviewed):
            return balance_checks({'headers': ['', '', '', *['' for _ in table['columns']]],
                'rows': [{'code': line['code'], 'cells': line.get('reviewed_cells', line['cells']) if reviewed else line['cells']}
                         for line in table['lines']]})
        with localcontext() as precision:
            precision.prec = 64
            raw_checks, current_checks = checks(False), checks(report.get('dataset_approved', False))
        for raw, current in zip(raw_checks, current_checks):
            if raw['status'] != 'fail' and current['status'] != 'fail':
                continue
            codes = BALANCE_RELATIONS[current['check']]
            detail = (f'{codes[0]} − ({codes[1]} + {codes[2]}) = {current["difference_raw"]} '
                      f'{(table["metadata"].get("unit_evidence") or {}).get("unit") or "đơn vị nguồn chưa rõ"}. '
                      'Đây là chênh lệch số học, chưa kết luận ô nào sai.')
            add(f'balance:{table["key"]}:{current["check"]}:{current["column"]}', 'calculation',
                'Phép cộng bảng cân đối chưa khớp', detail,
                source_targets(report, table['key'], codes, current['column']), current['status'] == 'pass')

    method = (report.get('processing') or {}).get('cash_flow_method')
    raw_periods = annual_period_checks(report.get('statements', []), method)
    effective_periods = annual_period_checks(report.get('statements', []), method, reviewed=report.get('dataset_approved', False))
    period_key = lambda c: (c['statement_key'], c['column_position'])
    original_periods = {period_key(c): c for c in raw_periods}
    current_periods = {period_key(c): c for c in effective_periods}
    for key in sorted(original_periods.keys() | current_periods.keys()):
        raw = original_periods.get(key, {})
        current = current_periods.get(key)
        if current is None:
            current = {**raw, 'status': 'unavailable', 'difference_vnd': None}
        if raw.get('status') != 'different' and current['status'] != 'different':
            continue
        targets = []
        for table in report['statements']:
            code = '50' if table['statement_type'] == 'income_statement' else '01' if table['statement_type'] == 'cash_flow_indirect' else None
            if code:
                for index, column in enumerate(table['columns']):
                    if column.get('fiscal_year') == current['fiscal_year'] and column.get('column_role') == current['column_role']:
                        targets.extend(source_targets(report, table['key'], [code], index))
        add(f'period:{current["statement_key"]}:{current["column_position"]}', 'period',
            f'LNTT giữa KQKD và LCTT không khớp kỳ {current["fiscal_year"]}',
            f'Chênh lệch {current["difference_vnd"]} VND. Đối chiếu kỳ và cột, không tự đổi kỳ theo độ lớn số.',
            targets, current['status'] == 'matched')

    if statement_source_kind(report) == 'ssc_table' and method == 'indirect':
        from backend.cash_flow_bridge import analyze_cash_flow, OPERANDS
        bridge = analyze_cash_flow([report], 'preview', [report['fiscal_year']])['periods'][0]
        raw_report = deepcopy(report)
        raw_report['dataset_approved'] = False
        from backend.extraction.statements import validate_statement_periods
        raw_report['statements'], _ = validate_statement_periods(raw_report['statements'], method)
        raw_bridge = analyze_cash_flow([raw_report], 'preview', [report['fiscal_year']])['periods'][0]
        for role in ['current', 'previous']:
            period = bridge[role]
            input_reasons = {'missing_financial_row', 'ambiguous_financial_row', 'empty_financial_cell',
                             'invalid_financial_cell', 'unresolved_line_definition', 'unmapped_operating_line'}
            raw_inputs = {i['code']: i for i in raw_bridge[role]['issues'] if i['reason'] in input_reasons}
            current_inputs = {i['code']: i for i in period['issues'] if i['reason'] in input_reasons}
            for code in sorted(raw_inputs.keys() | current_inputs.keys()):
                problem = current_inputs.get(code, raw_inputs.get(code))
                targets = []
                hint = None
                for table in report.get('statements', []):
                    if table['statement_type'] == 'cash_flow_indirect' and table['metadata'].get('applicable'):
                        hint = {'statement_key': table['key']}
                        for index, column in enumerate(table['columns']):
                            if column.get('fiscal_year') == period['year'] and column.get('basis') == 'annual':
                                targets.extend(source_targets(report, table['key'], [code], index))
                available = period['lines'].get(code, {}).get('value') is not None
                add(f'cfo-input:{role}:{code}', 'normalization', f'{problem["label"]} · {period["year"]}',
                    REASONS[problem['reason']], targets, code not in current_inputs and available, review_target=hint)
            for check_key, codes, label in [
                ('subtotal_check', [*filter(lambda c: int(c) <= 7, OPERANDS), '08'], 'Tổng trung gian LCTT'),
                ('reconciliation', [*OPERANDS, '20'], 'Tổng dòng tiền kinh doanh'),
            ]:
                check = period[check_key]
                if check['status'] != 'different' and raw_bridge[role][check_key]['status'] != 'different':
                    continue
                targets = []
                for table in report.get('statements', []):
                    if table['statement_type'] == 'cash_flow_indirect' and table['metadata'].get('applicable'):
                        for index, column in enumerate(table['columns']):
                            if column.get('fiscal_year') == period['year'] and column.get('basis') == 'annual':
                                targets.extend(source_targets(report, table['key'], codes, index))
                add(f'cfo:{role}:{check_key}', 'calculation', f'{label} chưa khớp · {period["year"]}',
                    f'Số báo cáo − số tính = {check["residual"]["value"]} VND. Đối chiếu các dòng cấu thành; không tự tạo khoản điều chỉnh.', targets,
                    check['status'] in {'matched', 'within_rounding_bound'})
    return items


def cross_source_issues(reports):
    """Đặt cạnh nhau số cùng chỉ tiêu của các nguồn khác nhau trong cùng doanh nghiệp/năm/phạm vi.

    Mỗi bản có số khác nguồn khác nhận một mục riêng, vì hệ thống không biết
    nguồn nào đúng; hai phiên bản cùng nguồn không bị coi là mâu thuẫn nguồn. Ô trống đã có mục chuẩn hóa riêng nên không đem so. Mục chỉ
    «đã xử lý» khi số máy trích từng khác nhưng số đang dùng (sau sửa duyệt) đã trùng.
    """
    groups = {}
    for report in reports:
        groups.setdefault((report['ticker'], report['fiscal_year'], report.get('scope')), []).append(report)
    items = []
    for group in groups.values():
        if len({r['pipeline'] for r in group}) < 2:
            continue
        for code in RULES:
            entries = [(r, m) for r in group for m in r.get('metrics', []) if m['metric_code'] == code]
            sources = [{'run_id': r['run_id'], 'pipeline': r['pipeline'], 'value': m.get('value'),
                        'review_status': m.get('review_status')} for r, m in entries]
            for report, metric in entries:
                if metric.get('value') is None:
                    continue
                extracted = metric.get('extracted_value', metric['value'])
                others = [m for r, m in entries if r['pipeline'] != report['pipeline']]
                differs = any(other.get('value') not in {None, metric['value']} for other in others)
                raw_differs = any(other.get('extracted_value', other.get('value')) not in {None, extracted}
                                  for other in others)
                if not differs and not raw_differs:
                    continue
                proof = (metric.get('evidence') or {}).get('evidence') or {}
                items.append({**{k: report.get(k) for k in ['run_id', 'ticker', 'fiscal_year', 'pipeline', 'created_at', 'sha256']},
                              'id': f'report:{report["run_id"]}:source:{code}', 'category': 'cross_source',
                              'title': f'{metric["label"]} khác giữa các nguồn',
                              'detail': 'Cùng doanh nghiệp, năm và phạm vi nhưng số khác nhau giữa các nguồn. '
                                        'Chưa kết luận nguồn nào đúng; đối chiếu kỳ, cột và đơn vị trên chứng từ.',
                              'targets': source_targets(report, proof['statement_key'], [proof.get('row_code')]) if proof.get('statement_key') else [],
                              'metric_code': code, 'sources': sources, 'job': None, 'review_target': None,
                              'status': 'open' if differs else 'resolved',
                              'resolution': None if differs else 'Số đang dùng của các nguồn đã trùng nhau sau đối chiếu.'})
    return items


JOB_LABELS = {
    'collect': 'Thu thập BCTC SSC',
    'normalize': 'Chuẩn hóa BCTC SSC',
    'collect-dividends': 'Thu thập nguồn cổ tức',
    'refresh-watch': 'Cập nhật công bố SSC',
}


def retry_request(job):
    """Giữ đúng đầu vào tác vụ; frontend không phải đoán lại năm/ngày chốt từ dòng lỗi."""
    action = job['action']
    fields = {
        'collect': ('ticker', 'record_id') if job.get('record_id') else ('ticker', 'year'),
        'normalize': ('run_id',),
        'collect-dividends': ('ticker', 'year', 'end_year', 'as_of'),
        'refresh-watch': ('ticker',),
    }[action]
    return {'action': action, **{field: job[field] for field in fields if job.get(field) is not None}}


def job_issues(jobs):
    """Chạy xong nhưng thiếu nguồn vẫn cần xử lý; chạy lại không tự duyệt số liệu."""
    jobs = [job for job in jobs if job.get('action') in JOB_LABELS]

    def partial(job):
        summary = job.get('result') or {}
        return job.get('status') == 'completed' and any(
            summary.get(field) in INCOMPLETE_SOURCE_STATUSES
            for field in ('status', 'supplementary_status', 'supplementary_market_status'))

    def signature(job):
        return tuple(retry_request(job).items())

    completed = {}
    completed_years = {}
    for job in jobs:
        if job.get('status') == 'completed' and not partial(job):
            completed[signature(job)] = max(completed.get(signature(job), ''), job.get('started_at', ''))
            if job.get('action') == 'collect':
                key = (job.get('ticker'), job.get('year'))
                completed_years[key] = max(completed_years.get(key, ''), job.get('started_at', ''))
    def retried(job):
        # Lỗi tìm theo năm có thể được giải quyết bằng tin do người vận hành chọn;
        # năm của tin mới đã được collector xác minh, không lấy từ ngày đăng.
        latest = completed_years.get((job.get('ticker'), job.get('year')), '') if job.get('action') == 'collect' and not job.get('record_id') else completed.get(signature(job), '')
        return latest > job.get('started_at', '')
    return [{'id': 'job:' + job['id'],
             'category': 'processing' if job['action'] == 'normalize' or job.get('stage') == 'normalize' else 'collection',
             'ticker': job.get('ticker'), 'fiscal_year': job.get('year'), 'run_id': job.get('run_id'),
             'pipeline': 'ssc_html_statements_v1' if job['action'] in {'collect', 'normalize'} else None,
             'sha256': None, 'created_at': job.get('started_at'),
             'title': JOB_LABELS[job['action']] + (' bị gián đoạn' if job['status'] == 'interrupted'
                        else ' chưa đủ nguồn' if partial(job) else ' thất bại'),
             'detail': job.get('message', 'Chưa hoàn tất công việc.'), 'targets': [], 'metric_code': None,
             'status': 'resolved' if retried(job) else 'open',
             'resolution': 'Đã có lần chạy lại hoàn tất; số liệu của lần mới vẫn cần kiểm tra và duyệt.'
                           if retried(job) else None,
             'retry': retry_request(job),
             'job': {k: job.get(k) for k in ['id', 'action', 'ticker', 'year', 'end_year', 'as_of', 'run_id', 'record_id', 'stage', 'error_code']}}
            for job in sorted(jobs, key=lambda j: j.get('started_at', ''), reverse=True)
            if job.get('status') in {'failed', 'interrupted'} or partial(job)]


def selected_runs(reports, include_history):
    if include_history:
        return reports
    latest = {}
    for report in reports:
        key = (report['ticker'], report['fiscal_year'], report['scope'], report['pipeline'])
        if key not in latest or (report['created_at'], report['run_id']) > (latest[key]['created_at'], latest[key]['run_id']):
            latest[key] = report
    return list(latest.values())
