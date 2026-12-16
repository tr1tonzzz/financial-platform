"""Chạy UC1–UC6 trên API hiện hành và lưu dấu vết từ phản hồi thực tế.

Không duyệt hay sửa số tài chính. Chọn rõ bản đã duyệt và bộ cổ tức; bản
mới chờ duyệt được kiểm độc lập. --save-analysis lưu một snapshot thật.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class WorkflowCheck:
    def __init__(self, api_url, output):
        self.api_url = api_url.rstrip('/')
        self.output = Path(output)
        self.output.mkdir(parents=True, exist_ok=False)
        self.steps = []

    def request(self, uc, method, path, payload=None, expected=200, binary=False):
        data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
        request = Request(self.api_url+path, data=data, method=method,
                          headers={'Content-Type': 'application/json'} if data else {})
        try:
            response = urlopen(request, timeout=90)
        except HTTPError as error:
            response = error
        with response:
            raw = response.read()
            status = response.status
        malformed = False
        if binary:
            body = None
        else:
            try:
                body = json.loads(raw)
            except (UnicodeDecodeError, json.JSONDecodeError):
                malformed = True
                body = {'non_json_body': raw.decode('utf-8', errors='replace')[:8000]}
        self.steps.append({'uc': uc, 'method': method, 'path': path, 'request': payload,
                           'status': status, 'expected_status': expected,
                           'response': {'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()} if binary else body})
        self.write('trace.json', self.steps)
        if malformed:
            raise ValueError(f'{uc}: {method} {path} không trả JSON; đã giữ phản hồi để kiểm tra')
        if status != expected:
            raise ValueError(f'{uc}: {method} {path} trả HTTP {status}, cần {expected}')
        return raw if binary else body

    def write(self, name, payload):
        target = self.output/name
        temporary = target.with_suffix(target.suffix+'.tmp')
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(target)


def verify(check, *, ticker, report_ids, collection_id, peer_ticker, comparison_year, save_analysis=False, existing_analysis_id=None, collection_run=None):
    collection_execution = None
    if collection_run is not None:
        path = Path(collection_run)
        execution = json.loads(path.read_text(encoding='utf-8'))
        if (execution.get('completed') is not True or execution.get('source') != 'ssc'
                or execution.get('tickers') != [ticker]):
            raise ValueError('Chứng từ chạy thu thập không khớp luồng doanh nghiệp SSC')
        check.write('collection-execution.json', execution)
        collection_execution = {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                                'completed': execution['completed'], 'target_year': execution['target_year']}
    catalog = check.request('UC2', 'GET', '/reports')['reports']
    chosen = []
    for identifier in report_ids:
        report = check.request('UC2', 'GET', f'/reports/{identifier}')
        if (report['ticker'] != ticker or report['scope'] != 'consolidated'
                or report['pipeline'] != 'ssc_html_statements_v1' or not report['dataset_approved']):
            raise ValueError('Luồng xác nhận cần đúng các bộ bảng SSC đã duyệt của doanh nghiệp')
        chosen.append(report)
        raw = check.request('UC2', 'GET', f'/reports/{identifier}/source', binary=True)
        if hashlib.sha256(raw).hexdigest() != report['sha256']:
            raise ValueError('Nguồn trả qua API không khớp hash báo cáo')
        if report['has_attachment']:
            attachment = check.request('UC2', 'GET', f'/reports/{identifier}/source?attachment=true', binary=True)
            if hashlib.sha256(attachment).hexdigest() != report['source']['attachment_sha256']:
                raise ValueError('PDF đối chiếu không khớp chứng từ đã thu')
        check.request('UC2', 'GET', f'/reports/{identifier}/export.csv?approved_only=true', binary=True)
    years = sorted({r['fiscal_year'] for r in chosen})
    if len(years) != len(chosen):
        raise ValueError('Chỉ chọn một bản cho mỗi năm')
    base = {'run_ids': report_ids, 'start_year': min(years), 'end_year': max(years), 'mode': 'approved'}
    analysis = check.request('UC3', 'POST', '/analytics', {**base, 'kind': 'analysis'})
    check.write('financial-analysis.json', analysis)
    primary = next((r for r in chosen if r['fiscal_year'] == comparison_year), None)
    peer = next((r for r in catalog if r['ticker'] == peer_ticker and r['fiscal_year'] == comparison_year
                 and r['pipeline'] == 'ssc_html_statements_v1' and r['scope'] == 'consolidated'), None)
    if not primary or not peer or peer_ticker == ticker:
        raise ValueError('Cần doanh nghiệp tham khảo khác và cùng kỳ để kiểm UC4')
    comparison = {'kind': 'comparison', 'run_ids': [primary['run_id'], peer['run_id']],
                  'baseline': ticker, 'start_year': comparison_year, 'end_year': comparison_year}
    for mode in ['preview', 'approved']:
        result = check.request('UC4', 'POST', '/analytics', {**comparison, 'mode': mode})
        check.write(f'company-comparison-{mode}.json', result)
    source = check.request('UC5', 'GET', f'/dividend-collections/{collection_id}')['ledger']
    if source['payload']['ticker'] != ticker or (source['review'] or {}).get('decision') != 'approved':
        raise ValueError('Bộ cổ tức được chọn chưa có quyết định duyệt phù hợp')
    dividend_selection = {**base, 'kind': 'dividend', 'dividend_collection_id': collection_id, 'source_policy': 'ssc_only'}
    dividend = check.request('UC5', 'POST', '/analytics', dividend_selection)
    check.write('dividend-analysis.json', dividend)
    if any(p['supplement_run_id'] is not None or p['policy'] != 'ssc_only' for p in dividend['financial_source_plan']):
        raise ValueError('Luồng SSC đã lấy số từ nguồn khác')
    saved_id = existing_analysis_id
    if save_analysis:
        saved = check.request('UC5', 'POST', '/dividend-analyses', {
            'selection': dividend_selection, 'expected_snapshot': dividend['snapshot_id'],
            'note': f'Luồng {ticker} UC1–UC6 phục vụ kiểm chứng và dựng diagram. Dùng các bản đã duyệt được chọn rõ; không chuyển quyết định sang bản thu mới.'}, expected=201)
        saved_id = saved['id']
    if saved_id is not None:
        replay = check.request('UC5', 'GET', f'/dividend-analyses/{saved_id}')
        if replay['analysis'] != dividend:
            raise ValueError('Bản mở lại không giữ nguyên snapshot')
        download = check.request('UC5', 'GET', f'/dividend-analyses/{saved_id}?download=true', binary=True)
        # Tệp xuất chứa cả ID, ghi chú và phân tích; kiểm phần số liệu, không
        # đòi bytes JSON trùng vì định dạng phản hồi có thể khác nhau.
        if json.loads(download)['analysis'] != dividend:
            raise ValueError('Bản tải xuống không khớp phân tích đã lưu')
    check.request('UC5', 'POST', '/dividend-analyses', {'selection': dividend_selection,
        'expected_snapshot': '0'*64, 'note': 'Kiểm xung đột: yêu cầu này phải bị từ chối và không tạo bản lưu.'}, expected=409)
    watch = check.request('UC6', 'GET', '/watchlist')
    company = next((c for c in watch['companies'] if c['ticker'] == ticker), None)
    if not company or company['disclosures']['status'] != 'complete':
        raise ValueError('Danh mục theo dõi cần được cập nhật đủ trước khi kiểm luồng')
    observation = company['disclosures']['observation_id']
    check.request('UC6', 'GET', f'/watchlist/{ticker}/observations/{observation}/source')
    latest = next(r for r in catalog if r['ticker'] == ticker and r['fiscal_year'] == comparison_year
                  and r['pipeline'] == 'ssc_html_statements_v1')
    latest_before = check.request('UC1', 'GET', f'/reports/{latest["run_id"]}')
    if latest['run_id'] != primary['run_id']:
        for mode in ['preview', 'approved']:
            check.request('UC6', 'GET', f'/report-comparison?before_id={primary["run_id"]}&after_id={latest["run_id"]}&mode={mode}')
    # Ca xung đột quyết định duyệt dùng revision cũ và phải rollback. Không
    # gửi yêu cầu duyệt có khả năng thành công lên dữ liệu doanh nghiệp thật.
    stale = {str(m['id']): m['review_revision'] for m in primary['metrics']}
    if not any(stale.values()):
        raise ValueError('Cần một bản đã duyệt để kiểm xung đột revision')
    key = next(k for k,v in stale.items() if v)
    stale[key] = 0
    check.request('UC1', 'POST', f'/reports/{primary["run_id"]}/reviews', {
        'reviewer': 'Kiểm tra xung đột, không duyệt', 'reason': 'Yêu cầu revision cũ phải bị từ chối.',
        'expected_revisions': stale}, expected=409)
    unchanged = check.request('UC1', 'GET', f'/reports/{primary["run_id"]}')
    if unchanged['dataset_review'] != primary['dataset_review']:
        raise ValueError('Kiểm xung đột đã làm thay đổi quyết định duyệt')
    latest_after = check.request('UC1', 'GET', f'/reports/{latest["run_id"]}')
    latest_unchanged = (latest_before['dataset_review'] == latest_after['dataset_review'] and
                        [(m['id'], m['review_revision']) for m in latest_before['metrics']] ==
                        [(m['id'], m['review_revision']) for m in latest_after['metrics']])
    if not latest_unchanged:
        raise ValueError('Duyệt của bản mới đã đổi trong lúc kiểm chứng; cần kiểm lại bối cảnh')
    output = {'ticker': ticker, 'years': years, 'report_ids': report_ids, 'dividend_collection_id': collection_id,
              'comparison_peer': {'ticker': peer_ticker, 'run_id': peer['run_id'], 'dataset_approved': peer['dataset_approved']},
              'latest_report': {'run_id': latest['run_id'], 'dataset_approved': latest['dataset_approved']},
              'saved_analysis_id': saved_id, 'saved_snapshot_id': dividend['snapshot_id'],
              'observation_id': observation, 'source_records': len(company['disclosures']['records']),
              'calendar_events': sum(e['ticker'] == ticker for e in watch['events']),
              'uc_checks': sorted({s['uc'] for s in check.steps}), 'http_checks': len(check.steps),
              'workflow_checks': 'passed', 'latest_report_review_unchanged': latest_unchanged,
              'collection_execution': collection_execution,
              'execution': {'api_url': check.api_url, 'python_version': platform.python_version(),
                            'verifier_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                            'inputs': {'ticker': ticker, 'report_ids': report_ids, 'collection_id': collection_id,
                                       'peer_ticker': peer_ticker, 'comparison_year': comparison_year,
                                       'save_analysis': save_analysis, 'existing_analysis_id': existing_analysis_id,
                                       'collection_run': str(collection_run) if collection_run is not None else None}},
              'finished_at': datetime.now(timezone.utc).isoformat()}
    check.write('verification.json', output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-url', required=True, help='URL kết thúc bằng /api')
    parser.add_argument('--ticker', required=True)
    parser.add_argument('--report-id', action='append', type=int, required=True)
    parser.add_argument('--collection-id', type=int, required=True)
    parser.add_argument('--peer-ticker', required=True)
    parser.add_argument('--comparison-year', type=int, required=True)
    parser.add_argument('--output-root', type=Path, required=True)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--save-analysis', action='store_true')
    actions.add_argument('--analysis-id', type=int)
    parser.add_argument('--collection-run', type=Path)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    check = WorkflowCheck(args.api_url, args.output_root/(args.ticker.upper()+'-'+stamp))
    result = verify(check, ticker=args.ticker.upper(), report_ids=args.report_id, collection_id=args.collection_id,
                    peer_ticker=args.peer_ticker.upper(), comparison_year=args.comparison_year, save_analysis=args.save_analysis,
                    existing_analysis_id=args.analysis_id, collection_run=args.collection_run)
    print(json.dumps({**result, 'output': str(check.output)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
