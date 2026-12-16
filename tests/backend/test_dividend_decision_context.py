"""Ý nghĩa đầu ra UC5: đủ năm, quan sát theo đợt và lịch nguồn có giới hạn."""
from copy import deepcopy

import pytest

from backend.dividends.history import analyze_history
from backend.dividends import analyze_dividends
from test_dividend_history import ledger, notice
from test_dividend_completeness import payment_ledger, schedule_amendment
from test_dividends import report


@pytest.mark.parametrize('mode', ['approved', 'preview'])
def test_partial_years_keep_observed_change_without_claiming_annual_growth(mode):
    source = ledger([notice('1', 2024, '800', '2025-06-20'), notice('2')], approved=True)
    source['review']['resolution']['complete_years'] = []
    original = deepcopy(source)
    history = analyze_history(source, [2024, 2025], mode)
    year = history['years'][1]
    assert year['changes']['growth']['value'] == '25.00'
    assert year['annual_changes']['growth']['value'] is None
    assert year['annual_changes']['growth']['reason'] == 'annual_comparison_not_confirmed'
    assert year['payout_percent']['label'] == 'DPS các đợt / EPS'
    summary = history['trend_summary']
    assert summary['transitions'] == []
    assert summary['observed_transitions'][0]['direction'] == 'increase'
    assert summary['longest_positive_streak_in_selection'] == 2
    assert summary['longest_confirmed_positive_streak_in_selection'] == 0
    assert summary['annual_comparable_years'] == 0
    assert source == original


@pytest.mark.parametrize('mode', ['approved', 'preview'])
def test_annual_growth_needs_both_confirmed_years_and_preserves_preview(mode):
    source = ledger([notice('1', 2024, '800', '2025-06-20'), notice('2')], approved=True)
    history = analyze_history(source, [2024, 2025], mode)
    assert history['years'][1]['annual_changes']['growth']['value'] == '25.00'
    assert history['years'][1]['annual_changes']['growth']['status'] == ('preview' if mode == 'preview' else 'available')
    assert history['years'][1]['payout_percent']['label'] == 'Payout cả năm'
    assert history['trend_summary']['longest_confirmed_positive_streak_in_selection'] == 2
    source['review']['resolution']['complete_years'] = [2025]
    result = analyze_history(source, [2024, 2025], mode)
    assert result['years'][1]['annual_changes']['growth']['value'] is None
    assert result['trend_summary']['longest_confirmed_positive_streak_in_selection'] == 1


def test_confirmed_zero_has_delta_but_no_infinite_growth_and_year_gap_breaks_chain():
    source = ledger([notice('1', 2024, '0', '2025-06-20'), notice('2')], approved=True)
    history = analyze_history(source, [2024, 2025], 'approved')
    assert history['years'][1]['annual_changes']['delta']['value'] == '1000'
    assert history['years'][1]['annual_changes']['growth']['reason'] == 'nonpositive_denominator'
    source['payload']['notices'][0]['components'][0]['profit_year'] = 2023
    source['review']['resolution']['complete_years'] = [2023, 2025]
    result = analyze_history(source, [2023, 2025], 'approved')
    assert result['years'][1]['annual_changes']['delta']['reason'] == 'missing_previous_year'
    assert result['trend_summary']['longest_positive_streak_in_selection'] == 1


def test_observed_positive_streak_does_not_need_a_share_conversion_factor():
    source = ledger([notice('1', 2024, '800', '2025-06-20'), notice('2')], approved=True)
    orphan = {'notice_id': 'stock', 'kind': 'share_registration', 'published_date': '2026-06-01',
              'reasons': [], 'parse_status': 'needs_resolution'}
    source['payload']['notices'].append(orphan)
    history = analyze_history(source, [2024, 2025], 'approved', reference='2026-10-17')
    assert history['years'][0]['reference_dps']['value'] is None
    assert history['trend_summary']['longest_positive_streak_in_selection'] == 2
    assert history['trend_summary']['annual_comparable_years'] == 0
    assert history['trend_summary']['transitions'] == []


def test_calendar_groups_payment_year_separately_without_summing_unmatched_dps():
    first = notice('1', 2024, '800', '2025-06-20')
    first['scheduled_payment_date'] = '2025-08-01'
    second = notice('2', 2024, '1200', '2026-06-20')
    second['scheduled_payment_date'] = '2026-08-01'
    source = ledger([second, first, notice('3')], approved=True)
    original = deepcopy(source)
    calendar = analyze_history(source, [2024, 2025], 'approved')['payment_calendar']
    assert [row['profit_year'] for row in analyze_history(source, [2024, 2025], 'approved')['payment_timeline']] == [2024, 2024, 2025]
    assert calendar['scope'] == 'selected_profit_years'
    assert calendar['profit_years'] == [2024, 2025]
    assert calendar['confirmed_received'] is False
    assert [g['payment_year'] for g in calendar['groups']] == [2025, 2026, None]
    assert calendar['groups'][1]['items'][0]['profit_year'] == 2024
    assert calendar['groups'][2]['items'][0]['schedule_reason'] == 'missing_payment_schedule'
    assert all('total_dps' not in group for group in calendar['groups'])
    assert source == original


def test_calendar_uses_effective_schedule_and_never_a_stale_unresolved_date():
    source = payment_ledger(schedule_amendment())
    calendar = analyze_history(source, [2025], 'preview')['payment_calendar']
    assert calendar['groups'][0]['items'][0]['scheduled_payment_date'] == '2026-07-30'
    source['payload']['notices'][1]['source_text'] = 'Nội dung sửa chưa xác định'
    result = analyze_history(source, [2025], 'preview')['payment_calendar']
    assert result['groups'][0]['payment_year'] is None
    assert result['groups'][0]['items'][0]['schedule_reason'] == 'unresolved_amendment'
    source['payload']['notices'][1]['reference_dates'] = ['2020-01-01']
    result = analyze_history(source, [2025], 'preview')['payment_calendar']
    assert result['groups'][0]['payment_year'] is None


def test_calendar_does_not_add_unselected_profit_year_or_unreviewed_installment():
    source = ledger([notice('1', 2024), notice('2')], approved=True)
    source['review']['resolution']['notice_ids'] = ['1']
    assert analyze_history(source, [2025], 'approved')['payment_calendar']['groups'] == []
    preview = analyze_history(source, [2025], 'preview')['payment_calendar']
    assert [i['notice_id'] for g in preview['groups'] for i in g['items']] == ['2']


def add_cash_metric(financial, value='0', approved=True):
    year = financial['fiscal_year']
    financial['metrics'].append({'metric_code': 'cash_equivalents', 'value': value,
        'approved_value': value if approved else None, 'review_status': 'approved' if approved else 'pending_review',
        'unit': 'VND', 'evidence': {'ticker': 'SYN', 'fiscal_year': year, 'scope': 'consolidated',
                                 'period_kind': 'instant', 'as_of_date': f'{year}-12-31'}})


def test_context_reuses_zero_cash_without_borrowing_balance_from_next_year():
    financial = report()
    add_cash_metric(financial)
    original = deepcopy(financial)
    result = analyze_dividends([financial], requested_years=[2024, 2025])
    assert result['points'][1]['financial_context']['cash_equivalents']['value'] == '0'
    previous = result['points'][0]['financial_context']['cash_equivalents']
    assert previous['value'] is None and previous['reason'] == 'missing_comparative_balance'
    assert 'net_income_parent' in result['points'][1]['financial_context']
    assert financial == original


@pytest.mark.parametrize('defect, reason', [('rejected', 'rejected'), ('unsupported', 'unsupported_statement_source'),
                                         ('unreviewed', 'not_approved'), ('wrong_period', 'incompatible_period')])
def test_context_keeps_source_review_and_period_guards(defect, reason):
    financial = report()
    add_cash_metric(financial, '900', approved=defect != 'unreviewed')
    if defect == 'rejected':
        financial['dataset_review']['decision'] = 'rejected'
    elif defect == 'unsupported':
        financial['source']['context_status'] = 'unknown'
    elif defect == 'wrong_period':
        financial['metrics'][-1]['evidence']['as_of_date'] = '2024-12-31'
    cell = analyze_dividends([financial])['points'][0]['financial_context']['cash_equivalents']
    assert cell['value'] is None and cell['reason'] == reason
    preview = analyze_dividends([financial], mode='preview')['points'][0]['financial_context']['cash_equivalents']
    assert preview['value'] == ('900' if defect == 'unreviewed' else None)


def test_missing_financial_report_keeps_calendar_and_does_not_create_context_zero():
    output = analyze_dividends([], ledger=ledger(), mode='preview')
    assert output['history']['payment_calendar']['groups']
    for point in output['points']:
        assert all(v['value'] is None and v['reason'] == 'missing_report' for v in point['financial_context'].values())


def test_cross_year_payment_selection_uses_updated_date_and_preview_plan():
    from backend.extraction.dividend_policy import cash_plan_facts
    from backend.dividends.export import audit_package
    import csv
    import io
    import json
    import zipfile

    installment = notice('1', 2024, '800', '2025-06-20')
    installment['scheduled_payment_date'] = '2025-07-01'
    source = ledger([installment], approved=True)
    assert analyze_history(source, [2025], 'approved')['payment_year_groups'][0]['items'][0]['profit_year'] == 2024
    plans = cash_plan_facts('Kế hoạch cổ tức tiền mặt năm 2024: 1.000 đồng/cp.')
    assert not cash_plan_facts('Kế hoạch cổ tức tiền mặt năm 2024: tối thiểu 1.000 đồng/cp.')
    source['payload']['disclosure_evidence'] = {'cash_plans': plans}
    history = analyze_history(source, [2024], 'preview')
    comparison = history['years'][0]['plan_comparison']
    assert comparison['percent'] == '80' and comparison['difference'] == '-200'
    assert analyze_history(source, [2024], 'approved')['years'][0]['plan_comparison']['percent'] is None
    content = {'analysis': {'history': history}}
    with zipfile.ZipFile(io.BytesIO(audit_package(content))) as archive:
        assert json.loads(archive.read('analysis.json')) == content
        steps = list(csv.DictReader(io.StringIO(archive.read('dividend-steps.csv').decode('utf-8-sig'))))
        assert any(row['step'] == 'percent' and row['operand_or_result'] == '80' for row in steps)


def test_cash_plan_approval_uses_exact_source_and_keeps_schedule_separate():
    from backend.collection.dividend_pdf import add_document
    from backend.dividends.review import validate_resolution
    from backend.extraction.dividend_policy import cash_plan_candidates

    installment = notice('1', 2024, '800', '2025-06-20')
    installment['scheduled_payment_date'] = '2025-07-01'
    source = ledger([installment], approved=True)
    payload = source['payload']
    payload['provenance'] = []
    ref = {'filename': 'Nghị quyết.pdf', 'url': 'urn:sha256:' + 'b'*64, 'sha256': 'b'*64}
    add_document(payload, ref, [{'page': 1, 'method': 'pdf_text',
        'text': 'NGHỊ QUYẾT\nKế hoạch cổ tức tiền mặt năm 2024: 1.000 đồng/cp.'}],
        'resolution', '2025-04-01')
    plan, = cash_plan_candidates(payload)
    resolution = source['review']['resolution']
    resolution['cash_plan_evidence'] = {'2025': plan['evidence_id']}
    with pytest.raises(ValueError, match='đúng năm'):
        validate_resolution(payload, resolution)
    resolution['cash_plan_evidence'] = {'2024': plan['evidence_id']}
    validate_resolution(payload, resolution)
    history = analyze_history(source, [2024], 'approved')
    comparison = history['years'][0]['plan_comparison']
    assert comparison['status'] == 'approved' and comparison['percent'] == '80'
    assert comparison['reviewed_source']['source']['sha256'] == 'b'*64
    assert comparison['announced_dps'] == '800'
    assert history['payment_calendar']['groups'][0]['items'][0]['scheduled_payment_date'] == '2025-07-01'
    resolution.update(workflow_version=2, notice_ids=[], complete_years=[])
    assert analyze_history(source, [2024], 'approved')['years'][0]['plan_comparison']['percent'] is None


def test_notice_referring_to_earlier_profit_year_does_not_extend_catalog_coverage():
    source = ledger([notice('1', 2024)], approved=True)
    source['payload']['start_year'] = 2025
    result = analyze_history(source, [2024], 'approved')['years'][0]
    assert result['within_collection_period'] is False
    assert result['payout_percent']['value'] is None
    assert result['known_dps']['reason'] == 'outside_collection_period'


def test_cash_plan_keeps_profit_floor_separate_from_fixed_dps():
    from decimal import Decimal
    from backend.extraction.dividend_policy import cash_plan_facts

    floor = cash_plan_facts('Mức cổ tức bằng tiền năm 2025 tối thiểu bằng 50% kế hoạch lợi nhuận sau thuế hợp nhất')[0]
    assert floor['planned_dps'] is None
    assert floor['minimum_percent'] == '50'
    assert floor['basis'] == 'planned_consolidated_profit'
    fixed = cash_plan_facts('Kế hoạch cổ tức tiền mặt năm 2025: 12,5% mệnh giá (10.000 đồng/cp)')[0]
    assert Decimal(fixed['planned_dps']) == Decimal(1250)
    assert not cash_plan_facts('Kế hoạch cổ tức tiền mặt năm 2025: 1.000 đồng/cp đến 1.200 đồng/cp')
