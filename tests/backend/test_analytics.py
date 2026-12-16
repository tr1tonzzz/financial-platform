"""Ca tài chính giả định kiểm toán học, kỳ, duyệt và truy vết; không là số chuẩn doanh nghiệp."""
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend.analytics import analyze_reports
from backend.api.app import create_app
from backend.api.service import ReportReader
from backend.extraction.parser import RULES
from backend.settings import load_settings
from backend.storage.database import Database


def report(ticker='SYN', year=2025, run=1, **values):
    defaults = dict(zip(RULES, ['100', '-10', '20', '1000', '300', '700']))
    defaults.update(values)
    metrics = []
    for index, (code, value) in enumerate(defaults.items()):
        instant = code not in {'net_income_total', 'cfo'}
        evidence = {'ticker': ticker, 'fiscal_year': year, 'scope': 'consolidated',
                    'period_kind': 'instant' if instant else 'duration'}
        evidence.update({'as_of_date': f'{year}-12-31'} if instant else
                        {'period_start': f'{year}-01-01', 'period_end': f'{year}-12-31'})
        metrics.append({'id': run*10+index, 'metric_code': code, 'label': code,
                        'value': value, 'approved_value': value, 'review_status': 'approved',
                        'review_revision': index+1, 'unit': 'VND', 'evidence': evidence})
    return {'run_id': run, 'ticker': ticker, 'company_name': 'Synthetic issuer', 'fiscal_year': year,
            'scope': 'consolidated', 'sha256': str(run)*64, 'metrics': metrics,
            'source': {'url': 'https://example.invalid'}, 'dataset_approved': True}


def test_exact_levels_ratios_negative_cfo_and_unchanged_inputs():
    original = report(total_assets='123456789012345678901234567890')
    before = deepcopy(original)
    output = analyze_reports([original])
    p = output['series'][0]['points'][0]
    assert p['metrics']['total_assets']['value'] == '123456789012345678901234567890'
    assert p['ratios']['cash_conversion']['value'] == '-0.1'
    assert p['ratios']['cash_conversion']['operands'] == ['cfo', 'net_income_total']
    assert original == before
    assert output['snapshot_id'] == analyze_reports([original])['snapshot_id']
    original['metrics'][0]['review_revision'] = 99
    assert output['snapshot_id'] != analyze_reports([original])['snapshot_id']


@pytest.mark.parametrize('income', ['0', '-100'])
def test_nonpositive_income_has_delta_but_no_ratio_or_growth(income):
    output = analyze_reports([report(year=2024, net_income_total=income), report(run=2, net_income_total='50')])
    points = output['series'][0]['points']
    assert points[0]['ratios']['cash_conversion']['reason'] == 'nonpositive_denominator'
    assert points[1]['changes']['net_income_total']['delta']['value'] == str(50-int(income))
    assert points[1]['changes']['net_income_total']['growth']['reason'] == 'nonpositive_denominator'


def test_gap_in_years_is_never_treated_as_adjacent():
    output = analyze_reports([report(year=2023), report(run=2)])
    points = output['series'][0]['points']
    assert output['years'] == [2023, 2024, 2025]
    assert points[1]['run_id'] is None
    assert points[1]['metrics']['cfo']['value'] is None
    assert points[2]['changes']['cfo']['delta']['reason'] == 'missing_previous_year'


def test_review_context_unit_and_period_are_checked_per_metric():
    r = report()
    m = r['metrics'][0]
    m.update(review_status='pending_review', approved_value=None)
    assert analyze_reports([r])['series'][0]['points'][0]['metrics'][m['metric_code']]['reason'] == 'not_approved'
    assert analyze_reports([r],mode='preview')['series'][0]['points'][0]['metrics'][m['metric_code']]['value'] == m['value']
    m['review_status'] = 'rejected'
    assert analyze_reports([r],mode='preview')['series'][0]['points'][0]['metrics'][m['metric_code']]['reason'] == 'rejected'
    m['review_status'] = 'approved'
    m['evidence']['scope'] = 'separate'
    assert analyze_reports([r])['series'][0]['points'][0]['metrics'][m['metric_code']]['reason'] == 'incompatible_context'
    m['evidence']['scope'] = 'consolidated'
    m['evidence']['period_start'] = '2025-07-01'
    assert analyze_reports([r])['series'][0]['points'][0]['metrics'][m['metric_code']]['reason'] == 'incompatible_period'
    m['evidence']['period_start'] = '2025-01-01'
    m['unit'] = 'USD'
    assert analyze_reports([r])['series'][0]['points'][0]['metrics'][m['metric_code']]['reason'] == 'incompatible_unit'


def test_comparison_baseline_partial_median_and_ratio_difference():
    a, b = report('AAA', cfo='80'), report('BBB',run=2, net_income_total='50',cfo='60')
    output = analyze_reports([a,b],kind='comparison',baseline='AAA')
    items = output['comparisons'][0]['items']
    assert items['net_income_total']['median']['value'] == '75'
    assert items['net_income_total']['differences']['BBB']['delta']['value'] == '-50'
    assert items['cash_conversion']['differences']['BBB']['delta']['value'] == '0.4'
    b['metrics'][0]['review_status'] = 'pending_review'
    partial = analyze_reports([a,b],kind='comparison',baseline='AAA')['comparisons'][0]['items']['net_income_total']
    assert partial['sample_count'] == 1 and partial['sample_total'] == 2
    assert partial['sample_tickers'] == ['AAA']
    assert partial['differences']['BBB']['delta']['value'] is None


def test_duplicate_versions_scope_and_group_constraints():
    r = report()
    with pytest.raises(ValueError,match='phiên bản'):
        analyze_reports([r, report(run=2)])
    with pytest.raises(ValueError,match='bị chọn lặp'):
        analyze_reports([r,r])
    with pytest.raises(ValueError,match='một doanh nghiệp'):
        analyze_reports([r,report('OTHER',run=2)])
    with pytest.raises(ValueError,match='làm mốc'):
        analyze_reports([r,report('OTHER',run=2)],kind='comparison',baseline='MISSING')
    r['scope'] = 'separate'
    with pytest.raises(ValueError,match='hợp nhất'):
        analyze_reports([r])


def test_analysis_route_validates_and_passes_explicit_versions():
    class Reader:
        def analyze(self,**kwargs):
            assert kwargs == {'run_ids':[1], 'mode':'approved','kind':'analysis','baseline':None}
            return analyze_reports([report()])
    with TestClient(create_app(None, Reader())) as client:
        assert client.post('/api/analytics',json={'run_ids':[1]}).status_code == 200
        assert client.post('/api/analytics',json={'run_ids':[]}).status_code == 422
        assert client.post('/api/analytics',json={'run_ids':[1], 'mode':'unknown'}).status_code == 422


def test_live_database_snapshot_is_read_only_and_keeps_review_gate():
    settings = load_settings(Path(__file__).resolve().parents[2]/'config/pipeline.json')
    if not settings.database_env.exists():
        pytest.skip('Local PostgreSQL not configured')
    with Database.from_env_file(settings.database_env) as database:
        reader = ReportReader(database.sessions, settings.workspace)
        summaries = reader.reports()
        if not summaries:
            pytest.skip('No stored reports')
        ids = [r['run_id'] for r in summaries if r['ticker']==summaries[0]['ticker']]
        # Chọn rõ một phiên bản cho mỗi năm, không đưa các phiên bản trùng vào phép tính.
        selected = list({r['fiscal_year']:r['run_id'] for r in summaries if r['run_id'] in ids}.values())
        result = reader.analyze(selected, 'approved', 'analysis')
        for p in result['series'][0]['points']:
            for v in p['metrics'].values():
                assert v['value'] is None or v['review_status']=='approved'
        assert reader.reports() == summaries


def test_requested_period_preserves_missing_leading_and_trailing_years():
    result = analyze_reports([report()], requested_years=[2024, 2025, 2026])
    points = result['series'][0]['points']
    assert result['years'] == [2024, 2025, 2026]
    assert points[0]['run_id'] is None and points[-1]['run_id'] is None
    assert points[1]['run_id'] == 1
    assert points[1]['changes']['net_income_total']['growth']['reason'] == 'missing_previous_year'
    assert points[0]['metrics']['cfo']['value'] is None


def test_live_requested_period_validates_selected_records():
    settings = load_settings(Path(__file__).resolve().parents[2]/'config/pipeline.json')
    if not settings.database_env.exists():
        pytest.skip('Local PostgreSQL not configured')
    with Database.from_env_file(settings.database_env) as database:
        reader = ReportReader(database.sessions, settings.workspace)
        summaries = reader.reports()
        if not summaries:
            pytest.skip('No stored reports')
        r = summaries[0]
        for start, end in [(r['fiscal_year']+1,r['fiscal_year']+2), (2025,2024), (1900,2025), (2024,None)]:
            with pytest.raises(ValueError):
                reader.analyze([r['run_id']], 'approved', 'analysis', start_year=start, end_year=end)
        output = reader.analyze([r['run_id']], 'approved', 'analysis', start_year=r['fiscal_year']-1, end_year=r['fiscal_year'])
        assert output['years'] == [r['fiscal_year']-1, r['fiscal_year']]
        assert output['series'][0]['points'][0]['run_id'] is None
