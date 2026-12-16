"""Kiểm thao tác UC6 trên web đang chạy bằng nguồn đã thu.

Ví dụ: python tests/frontend/watchlist_browser.py --config config/pipeline.json
--ticker VNM --app-url http://127.0.0.1:4173 --api-url http://127.0.0.1:8000
Chỉ giả lập lựa chọn theo dõi trong trình duyệt; không sửa danh sách thật.
"""
import argparse
import json
from pathlib import Path
from playwright.sync_api import sync_playwright
from backend.settings import load_settings
from backend.watchlist import calendar_events


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True)
    parser.add_argument('--ticker', required=True)
    parser.add_argument('--app-url', required=True)
    parser.add_argument('--api-url', required=True)
    parser.add_argument('--screenshot', type=Path)
    args = parser.parse_args()
    settings = load_settings(args.config)
    ticker = args.ticker.upper()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        try:
            page = browser.new_page(viewport={'width':1440, 'height':1000})
            actual_before = page.request.get(args.api_url+'/api/watchlist').json()
            reports = page.request.get(args.api_url+'/api/reports').json()['reports']
            selected = [r for r in reports if r['ticker']==ticker and r['pipeline']=='ssc_html_statements_v1']
            paths = sorted((settings.workspace/'data/raw/ssc/watchlist').glob(ticker+'-*/catalog.json'))
            assert paths, 'Cần thu danh mục thực tế trước khi kiểm thử'
            raw = json.loads(paths[-1].read_text())
            ledger = page.request.get(args.api_url+'/api/dividends/'+ticker).json()['ledger']
            assert ledger and raw['status']=='complete'
            records = [{**r, 'newly_observed':False} for r in raw['records']]
            company = {'ticker':ticker, 'company_name':records[0]['company_name'], 'created_at':raw['retrieved_at'],
                'dividend_collection_id':ledger['id'], 'dividend_as_of':ledger['payload']['as_of'],
                'disclosures':{'observation_id':1, 'observed_at':raw['retrieved_at'], 'previous_observed_at':None,
                    'latest_attempt_at':raw['retrieved_at'], 'status':'complete', 'baseline':True,
                    'requested_sections':raw['requested_sections'], 'records':records, 'new_count':0,
                    'not_seen_count':0, 'errors':[]}}
            state = {'selected':False}
            analytics, errors = [], []
            def watch(route):
                method = route.request.method
                if method=='POST': state['selected']=True
                if method=='DELETE': state['selected']=False
                body = ({'companies':[company], 'events':calendar_events(ledger), 'reports':selected}
                    if state['selected'] else {'companies':[], 'events':[], 'reports':[]}) if method=='GET' else company
                route.fulfill(status=200, content_type='application/json', body=json.dumps(body))
            page.route('**/api/watchlist', watch)
            page.route('**/api/watchlist/'+ticker, watch)
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('request', lambda req: analytics.append(req.post_data_json)
                    if req.method=='POST' and req.url.endswith('/api/analytics') else None)
            page.goto(args.app_url, wait_until='networkidle')
            page.get_by_role('button', name='Theo dõi doanh nghiệp', exact=True).click()
            page.get_by_label('Mã doanh nghiệp theo dõi', exact=True).fill(ticker)
            page.get_by_role('button', name='Thêm theo dõi', exact=True).click()
            page.get_by_text(f'{len(records)} công bố khớp lựa chọn.', exact=True).wait_for()
            page.get_by_role('tab', name='Đối chiếu phiên bản', exact=True).click()
            # Chọn kỳ thật có ít nhất hai lượt SSC; không dùng ngày công bố
            # để suy năm báo cáo hoặc tự tạo một bản điều chỉnh.
            years = [y for y in {r['fiscal_year'] for r in selected}
                     if sum(r['fiscal_year']==y for r in selected)>1]
            assert years, 'Cần hai bản SSC cùng kỳ để kiểm đối chiếu'
            year = max(years)
            page.get_by_label('Doanh nghiệp và năm', exact=True).select_option(f'{ticker}:{year}')
            versions = sorted([r for r in selected if r['fiscal_year']==year], key=lambda r:(r['created_at'], r['run_id']))
            first, last = versions[0]['run_id'], versions[-1]['run_id']
            page.get_by_label('Bản trước', exact=True).select_option(str(first))
            page.get_by_label('Bản sau', exact=True).select_option(str(last))
            page.get_by_label('Chế độ đối chiếu', exact=True).select_option('preview')
            page.get_by_role('columnheader', name=f'Bản #{last}', exact=True).wait_for()
            with page.expect_request(lambda req: req.method=='POST' and req.url.endswith('/api/analytics')
                    and req.post_data_json.get('run_ids')==[last]):
                page.get_by_role('button', name=f'Phân tích bản #{last}', exact=True).click()
            page.get_by_role('heading', name='Phân tích tài chính doanh nghiệp', exact=True).wait_for()
            assert analytics[-1]['run_ids']==[last]
            assert analytics[-1]['start_year']==year and analytics[-1]['end_year']==year
            page.get_by_role('button', name='Theo dõi doanh nghiệp', exact=True).click()
            page.get_by_role('tab', name='Lịch sự kiện', exact=True).click()
            page.get_by_text('Ngày quyền từ CafeF', exact=True).first.wait_for()
            if args.screenshot:
                page.screenshot(path=str(args.screenshot), full_page=False)
            page.get_by_role('button', name='Bỏ theo dõi '+ticker, exact=True).click()
            page.get_by_text('Chưa theo dõi doanh nghiệp nào.', exact=False).wait_for()
            assert page.request.get(args.api_url+'/api/watchlist').json()==actual_before
            assert not errors, errors
            print(json.dumps({'browser_fixture_only':True, 'source_records':len(records),
                'calendar_events':len(calendar_events(ledger)), 'compared_runs':[first,last],
                'analysis_run_ids':analytics[-1]['run_ids'], 'workflow':'passed', 'page_errors':errors,
                'real_watchlist_unchanged':True}))
        finally:
            browser.close()


if __name__=='__main__':
    main()
