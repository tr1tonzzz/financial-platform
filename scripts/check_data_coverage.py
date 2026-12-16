"""Kiểm độ phủ dữ liệu đang lưu qua API; không thu, sửa số hoặc ghi quyết định duyệt.

Chạy cả lựa chọn mới nhất/xem thử và lựa chọn đã duyệt để phân biệt thiếu
dữ liệu với thiếu quyết định. Kết quả JSON chỉ phát sinh từ phản hồi API.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def request(api_url, path, payload=None):
    req = Request(api_url.rstrip('/') + path,
                  data=json.dumps(payload).encode() if payload is not None else None,
                  headers={'Content-Type': 'application/json'})
    with urlopen(req, timeout=90) as response:
        return json.load(response)


def selection(reports, collections, ticker, approved=False):
    """Giữ một bản cho mỗi kỳ và đúng phạm vi bộ cổ tức; không ghép quyết định."""
    sources = sorted([c for c in collections if c['ticker'] == ticker], key=lambda c: c['id'], reverse=True)
    # Audit the observed range for this ticker, even when the newest run covers only one year.
    if sources:
        first = min(c['start_year'] for c in sources)
        last = max(c['end_year'] for c in sources)
        covering = [c for c in sources if c['start_year'] <= first and c['end_year'] >= last]
    else:
        covering = []
    candidates = covering or sources
    ledger = next((c for c in candidates if approved and c['review_status'] == 'approved'), None) or next(iter(candidates), None)
    financial = [r for r in reports if r['ticker'] == ticker and r['scope'] == 'consolidated'
                 and r['pipeline'] == 'ssc_html_statements_v1'
                 and (ledger is None or ledger['start_year'] <= r['fiscal_year'] <= ledger['end_year'])]
    financial.sort(key=lambda r: (r['created_at'], r['run_id']), reverse=True)
    selected = {}
    for year in sorted({r['fiscal_year'] for r in financial}):
        options = [r for r in financial if r['fiscal_year'] == year]
        selected[year] = next((r for r in options if approved and r['dataset_approved']), None) or options[0]
    return list(selected.values()), ledger


def cells(values):
    return {key: {k: value[k] for k in ['value', 'reason', 'warnings', 'blockers', 'status'] if k in value}
            for key, value in values.items()}


def audit(api_url):
    reports = request(api_url, '/reports')['reports']
    collections = request(api_url, '/dividend-collections')['collections']
    output = {'started_at': datetime.now(timezone.utc).isoformat(), 'api_url': api_url,
              'checker_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'report_count': len(reports), 'collection_count': len(collections), 'companies': []}
    for ticker in sorted({r['ticker'] for r in reports} | {c['ticker'] for c in collections}):
        company = {'ticker': ticker, 'ssc_years': sorted({r['fiscal_year'] for r in reports
                   if r['ticker'] == ticker and r['pipeline'] == 'ssc_html_statements_v1'}), 'selections': {}}
        for label, approved in [('latest_preview', False), ('approved_selection', True)]:
            chosen, collection = selection(reports, collections, ticker, approved)
            if collection is None:
                company['selections'][label] = {'status': 'missing_dividend_collection'}
                continue
            query = {'kind': 'dividend', 'mode': 'approved' if approved else 'preview',
                     'run_ids': [r['run_id'] for r in chosen], 'dividend_collection_id': collection['id'],
                     'start_year': collection['start_year'], 'end_year': collection['end_year'], 'source_policy': 'ssc_only'}
            entry = {'request': query, 'collection_review': collection['review_status'],
                     'reports': [{'run_id': r['run_id'], 'year': r['fiscal_year'], 'dataset_approved': r['dataset_approved']}
                                 for r in chosen]}
            company['selections'][label] = entry
            try:
                analysis = request(api_url, '/analytics', query)
                history = analysis['history']
                supplement = history.get('market_event_supplement') or {}
                entry.update(status='checked', snapshot_id=analysis['snapshot_id'],
                    financial_sources=analysis.get('financial_source_plan'),
                    requirements=analysis['data_requirements'],
                    cafef={'status': supplement.get('status', 'not_collected'),
                           'observed_events': supplement.get('observed_events'),
                           'in_scope_events': len(supplement.get('events', [])),
                           'linked_notices': len(supplement.get('linked_notice_ids', [])),
                           'conflicts': supplement.get('conflicts', []), 'source': supplement.get('source')},
                    years=[{'year': y['year'], 'coverage': y['annual_coverage'],
                            'source_review_status': y['source_review_status'],
                            'metrics': cells({k: y[k] for k in ['known_dps', 'annual_dps', 'reference_dps', 'basic_eps', 'payout_percent']}),
                            'payout_basis': y.get('payout_basis')}
                           for y in history['years']],
                    cash_flow=[{'year': p['year'], 'inputs': cells(p['inputs'])} for p in analysis['points']])
            except HTTPError as error:
                # Giữ lỗi riêng cho từng lựa chọn; lỗi một công ty không biến
                # thành kết luận "đủ dữ liệu" hoặc xóa kết quả công ty khác.
                entry.update(status='error', http_status=error.code, detail=error.read().decode('utf-8'))
        output['companies'].append(company)
    output['finished_at'] = datetime.now(timezone.utc).isoformat()
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-url', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Chọn tệp kết quả mới để giữ lịch sử kiểm tra')
    result = audit(args.api_url)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'companies': len(result['companies']), 'output': str(args.output),
                      'errors': sum(s['status'] == 'error' for c in result['companies'] for s in c['selections'].values())}))


if __name__ == '__main__':
    main()
