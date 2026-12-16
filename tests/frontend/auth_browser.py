"""Role-aware navigation against synthetic API responses; no real accounts or data changed.

Run with a Vite server: python tests/frontend/auth_browser.py --app-url http://127.0.0.1:5179
"""
import argparse
import json
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--app-url', required=True)
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True)
        try:
            for role in ('investor', 'operator'):
                page = browser.new_page()
                calls, errors = [], []
                state = {'logged_in': True}
                page.on('pageerror', lambda error: errors.append(str(error)))
                # A previous operator's pending job must not be restored by an investor.
                page.add_init_script("sessionStorage.setItem('financial-watch-job', 'old-operator-job')")

                def api(route):
                    path = urlsplit(route.request.url).path
                    calls.append(path)
                    if path == '/api/auth/session':
                        body = {'configured': True, 'csrf_token': 'synthetic-csrf',
                                'user': {'username': f'synthetic-{role}', 'role': role} if state['logged_in'] else None}
                    elif path == '/api/auth/logout':
                        # A failed logout must not pretend the server cookie was revoked.
                        route.fulfill(status=503, json={'detail': 'Synthetic service unavailable'})
                        return
                    elif path == '/api/reports':
                        body = {'reports': []}
                    elif path == '/api/dividend-collections':
                        body = {'collections': []}
                    elif path == '/api/watchlist':
                        body = {'companies': [{'ticker': 'SYN', 'company_name': 'Synthetic company',
                            'disclosures': {'observed_at': None, 'records': [], 'errors': [],
                                            'requested_sections': [], 'not_seen_count': 0,
                                            'status': 'not_collected', 'new_count': 0}}],
                                'events': [], 'reports': []}
                    elif path.startswith('/api/jobs/'):
                        route.fulfill(status=404, json={'detail': 'Synthetic missing job'})
                        return
                    elif path == '/api/collection-options':
                        body = {'year_min': 1900, 'year_max': 2100, 'default_year': 2025,
                                'source': 'ssc', 'scope': 'consolidated', 'kinds': {}}
                    else:
                        route.fulfill(status=404, json={'detail': f'Unexpected synthetic route: {path}'})
                        return
                    route.fulfill(status=200, content_type='application/json', body=json.dumps(body))

                page.route('**/api/**', api)
                page.goto(args.app_url, wait_until='networkidle')
                manage = page.get_by_role('button', name='Quản lý dữ liệu', exact=True)
                if role == 'investor':
                    expect(manage).to_have_count(0)
                    expect(page.get_by_role('button', name='Đến quản lý dữ liệu', exact=True)).to_have_count(0)
                else:
                    expect(manage).to_be_visible()
                page.get_by_role('button', name='Theo dõi doanh nghiệp', exact=True).click()
                expect(page.get_by_text('Synthetic company', exact=True)).to_be_visible()
                refresh = page.get_by_role('button', name='Cập nhật SSC', exact=True)
                if role == 'investor':
                    expect(refresh).to_have_count(0)
                    assert not any(path.startswith('/api/jobs') for path in calls)
                else:
                    expect(refresh).to_be_visible()
                expect(page.get_by_role('button', name='Bỏ theo dõi SYN', exact=True)).to_be_visible()
                page.get_by_role('button', name='Đăng xuất', exact=True).click()
                expect(page.get_by_role('alert')).to_contain_text('Chưa đăng xuất được')
                expect(page.get_by_role('button', name='Đăng xuất', exact=True)).to_be_visible()
                assert not errors, errors
                page.close()
                print(f'{role}: navigation, job access and failed logout passed')
        finally:
            browser.close()


if __name__ == '__main__':
    main()
