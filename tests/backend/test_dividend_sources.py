"""Ưu tiên SSC theo phiên bản tài liệu; không ghép nhầm hoặc kế thừa duyệt."""
from copy import deepcopy
from decimal import Decimal

import pytest

from backend.dividends.sources import requires_eps_note
from backend.dividends import analyze_dividends
from test_dividends import eps_report
from test_dividend_history import pg, ledger, notice


def pair(ssc_value='500', pdf_value='500', *, approved=True):
    ssc = eps_report(value=ssc_value)
    ssc.update(run_id=1, created_at='2026-10-01', pipeline='ssc_html_statements_v1')
    ssc['source']['attachment_sha256'] = 'b' * 64
    pdf = eps_report(value=pdf_value, approved=approved)
    pdf.update(run_id=2, sha256='b' * 64, created_at='2026-10-02', pipeline='pdf_financial_statements_v1')
    pdf['source'].update(context_status='verified_pdf_statements', attachment_sha256=pdf['sha256'])
    pdf['processing'].update(all_pages_processed=True, extraction_method='paddle_detection_vietocr')
    return ssc, pdf


def test_later_stock_event_does_not_force_an_unrelated_eps_note():
    ssc, _ = pair()
    stock = {'notice_id': 'stock', 'kind': 'free_share_issue', 'published_date': '2026-09-01',
             'record_date': '2026-09-22', 'components': [], 'reasons': [], 'parse_status': 'parsed'}
    source = ledger([notice(record='2026-06-20'), stock], approved=True)
    assert not requires_eps_note(source, ssc)
    stock['published_date'] = '2025-01-01'
    assert requires_eps_note(source, ssc)


def test_identity_preserves_cash_amount_without_resolving_stock_or_unlocking_payout():
    source = ledger(approved=True)
    source['review']['resolution']['basis_complete'] = False
    stock = {'notice_id': 'stock', 'kind': 'share_registration', 'published_date': '2026-01-01',
             'record_date': '2026-02-01', 'components': [], 'reasons': [], 'parse_status': 'needs_resolution'}
    source['payload']['notices'].append(stock)
    ssc, _ = pair()
    data = analyze_dividends([ssc], ledger=source)['history']
    row = data['years'][0]
    assert data['reference_basis']['kind'] == 'cash_entitlement'
    assert row['reference_dps']['value'] == '1000' and row['basis_chain'] == []
    assert row['reference_dps']['basis_method'] == 'same_entitlement_basis'
    assert row['payout_percent']['value'] is None
    dated = analyze_dividends([ssc], ledger=source, reference_date='2026-10-17')['history']['years'][0]
    assert dated['reference_dps']['value'] is None


def test_source_policy_and_default_basis_survive_save_and_replay(pg, tmp_path):
    from fastapi.testclient import TestClient
    from backend.api.app import create_app
    from backend.api.service import ReportReader
    from backend.storage.dividends import store_collection, review_collection
    from test_dividend_history import source_payload
    payload, _ = source_payload(tmp_path)
    identifier = store_collection(payload, tmp_path, pg)
    review_collection(pg, identifier, 0, 'approved', 'Synthetic tester', 'Synthetic source check', {}, review_scope='all')
    selection = {'kind': 'dividend', 'run_ids': [], 'mode': 'approved', 'dividend_collection_id': identifier,
                 'start_year': 2025, 'end_year': 2025, 'source_policy': 'ssc_first'}
    with TestClient(create_app(None, ReportReader(pg, tmp_path))) as client:
        response = client.post('/api/analytics', json=selection)
        assert response.status_code == 200
        analysis = response.json()
        assert analysis['history']['reference_basis']['kind'] == 'cash_entitlement'
        saved = client.post('/api/dividend-analyses', json={'selection': selection, 'expected_snapshot': analysis['snapshot_id']})
        assert saved.status_code == 201
        replay = client.get('/api/dividend-analyses/'+str(saved.json()['id'])).json()['analysis']
        assert replay == analysis
        calendar = client.post('/api/analytics', json={**selection, 'reference_date': analysis['history']['reference_basis_date']}).json()
        assert calendar['history']['reference_basis']['kind'] == 'calendar_date'
        assert calendar['snapshot_id'] != analysis['snapshot_id']


@pytest.mark.parametrize('ticker', ['ABC', 'NEW99', 'XYZ'])
@pytest.mark.parametrize('year', [2018, 2022])
def test_dividend_calculation_is_independent_of_pilot_issuer_and_year(ticker, year):
    """Ca giả định cùng hợp đồng BCTC, không là số liệu của doanh nghiệp thật."""
    report = eps_report(year=year, value='550')
    report['ticker'] = ticker
    for metric in report['metrics']:
        metric['evidence']['ticker'] = ticker
    cash = notice('cash', year=year, dps='1375', record=f'{year+1}-03-10')
    cash.update(ticker=ticker, published_date=f'{year+1}-02-20',
                source_text=f'Tổng mức cổ tức bằng tiền năm {year}: 1.375 đồng/cổ phiếu.')
    source = ledger([cash], approved=True)
    source['payload'].update(ticker=ticker, start_year=year, end_year=year, as_of=f'{year+1}-10-20')
    source['review']['resolution'].update(workflow_version=2, notice_ids=['cash'], complete_years=[year],
        annual_cash_policies={str(year): {'decision': 'cash_dividend_total', 'notice_id': 'cash', 'total_dps_vnd': '1375'}})
    before = deepcopy([report, source])
    result = analyze_dividends([report], ledger=source)['history']['years'][0]
    assert result['year'] == year and result['coverage_confirmed']
    assert result['annual_dps']['value'] == result['reference_dps']['value'] == '1375'
    assert result['basic_eps']['value'] == '550' and Decimal(result['payout_percent']['value']) == Decimal('250')
    assert [report, source] == before


@pytest.mark.parametrize('value', ['0', '', 'abc', '500'])
def test_ssc_only_keeps_missing_zero_invalid_and_valid_values_without_pdf_substitution(value):
    from backend.dividends.sources import ssc_source_plan
    ssc, pdf = pair(value, '900')
    before = deepcopy([ssc, pdf])
    plan = ssc_source_plan([ssc], 'approved', requested_years=[2025])
    assert plan[0]['policy'] == 'ssc_only' and plan[0]['supplement_run_id'] is None
    analysis = analyze_dividends([ssc], ledger=ledger(approved=True), source_plan=plan)
    eps = analysis['history']['years'][0]['basic_eps']
    assert eps['value'] == (value if value in {'0', '500'} else None)
    if value == '0':
        assert 'zero_eps_requires_source_check' in plan[0]['manual_checks_by_year'][0]['reasons']
        assert analysis['history']['years'][0]['payout_percent']['value'] is None
    assert [ssc, pdf] == before
    with pytest.raises(ValueError, match='chỉ nhận bảng SSC'):
        ssc_source_plan([pdf], 'approved')


def test_ssc_only_manual_checks_cover_requested_comparative_year_without_ocr():
    from backend.dividends.sources import ssc_source_plan
    ssc, _ = pair()
    plan = ssc_source_plan([ssc], 'preview', requested_years=[2024, 2025])
    assert [item['year'] for item in plan[0]['manual_checks_by_year']] == [2024, 2025]
    assert plan[0]['attachment_role'] == 'manual_cross_check'
    assert ssc_source_plan([ssc], 'preview', requested_years=[2025])[0]['manual_checks_by_year'][0]['year'] == 2025
