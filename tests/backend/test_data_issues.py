"""Lỗi giả định kiểm luồng UC1; không ghi số tham chiếu hoặc tự duyệt dữ liệu thật."""
from copy import deepcopy
from types import SimpleNamespace
import pytest

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.jobs import JobRunner
from backend.data_issues import report_issues, job_issues, selected_runs, cross_source_issues
from test_cash_flow_bridge import report, row


def issue(items, text):
    return next(i for i in items if text in i['id'])


def test_zero_is_not_missing_and_a_rejected_value_remains_actionable():
    r = report()
    metric = r['metrics'][0]
    metric.update(value='0', reason=None, review_status='pending_review')
    assert not [i for i in report_issues(r) if i.get('metric_code') == metric['metric_code']]
    metric['review_status'] = 'rejected'
    assert issue(report_issues(r), 'metric:')['status'] == 'open'


def test_missing_metric_keeps_real_row_positions_and_is_not_silently_filled():
    r = report()
    metric = r['metrics'][1]
    metric.update(value=None, reason='missing_or_invalid_current_value', review_status='pending_review')
    before = deepcopy(r)
    item = issue(report_issues(r), 'metric:cfo')
    assert item['status'] == 'open' and item['metric_code'] == 'cfo'
    assert all(t['row_code'] == '20' for t in item['targets'])
    assert {t['column_position'] for t in item['targets']} == {0, 1}
    assert r == before
    metric.update(value='10', review_status='approved', evidence={'evidence': {'statement_key':'LCTT-GT','row_code':'20'}})
    assert issue(report_issues(r), 'metric:cfo')['status'] == 'resolved'


def test_balance_correction_is_rechecked_and_stale_approval_cannot_resolve_it():
    r = report()
    table = next(t for t in r['statements'] if t['statement_type'] == 'balance_sheet')
    lines = {line['code']:line for line in table['lines']}
    lines['270']['cells'][0] = '999999'
    lines['270']['reviewed_cells'][0] = '999999'
    before = deepcopy(r)
    problem = issue(report_issues(r), 'balance:BCDKT:assets_equal_funding:0')
    assert problem['status'] == 'open'
    assert {t['row_code'] for t in problem['targets']} == {'270','300','400'}
    assert all(t['column_position'] == 0 for t in problem['targets'])
    assert r == before
    from backend.extraction.statements import number
    lines['270']['reviewed_cells'][0] = str(number(lines['300']['cells'][0]) + number(lines['400']['cells'][0]))
    assert issue(report_issues(r), 'balance:BCDKT:assets_equal_funding:0')['status'] == 'resolved'
    r['dataset_approved'] = False
    assert issue(report_issues(r), 'balance:BCDKT:assets_equal_funding:0')['status'] == 'open'


def test_approved_report_with_cfo_mismatch_stays_open_and_maps_all_terms():
    r = report()
    row(r, '20')['cells'][0] = row(r, '20')['reviewed_cells'][0] = '99999'
    before = deepcopy(r)
    problem = issue(report_issues(r), 'cfo:current:reconciliation')
    assert problem['status'] == 'open' and 'VND' in problem['detail']
    assert {'01','09','20'} <= {t['row_code'] for t in problem['targets']}
    assert '08' not in {t['row_code'] for t in problem['targets']}
    assert r == before
    row(r, '20')['reviewed_cells'][0] = '1000'
    # Chỉ sửa về đúng tổng các khoản mới hết lỗi; không chỉ kiểm cờ đã duyệt.
    from backend.cash_flow_bridge import OPERANDS
    row(r,'20')['reviewed_cells'][0] = str(sum(int(row(r,c)['cells'][0]) for c in OPERANDS))
    assert issue(report_issues(r), 'cfo:current:reconciliation')['status'] == 'resolved'


def test_retry_only_resolves_same_job_scope_and_never_approves_financial_data():
    failed = {'id':'a'*32,'action':'collect','ticker':'AAA','year':2025,'run_id':None,
              'status':'failed','stage':'collect','started_at':'2026-10-01','message':'Không đọc được nguồn'}
    success = {**failed,'id':'b'*32,'status':'completed','started_at':'2026-10-02'}
    assert job_issues([failed,{**success,'year':2024}])[0]['status'] == 'open'
    assert job_issues([failed,{**success,'ticker':'BBB'}])[0]['status'] == 'open'
    fixed = job_issues([success, failed])[0]
    assert fixed['status'] == 'resolved' and 'vẫn cần kiểm tra và duyệt' in fixed['resolution']
    record = {**failed,'year':None,'record_id':'c'*64}
    assert job_issues([record,{**success,'record_id':'c'*64}])[0]['status'] == 'resolved'


@pytest.mark.parametrize('result', [
    {'supplementary_status': 'incomplete', 'supplementary_market_status': 'complete'},
    {'supplementary_status': 'complete', 'supplementary_market_status': 'incomplete'},
    {'supplementary_status': 'not_configured', 'supplementary_market_status': 'not_needed'},
    {'supplementary_status': 'not_requested', 'supplementary_market_status': 'primary_incomplete'},
])
def test_partial_dividend_collection_stays_actionable_and_retry_keeps_its_exact_range(result):
    partial = {'id':'a'*32, 'action':'collect-dividends', 'ticker':'AAA', 'year':2023,
               'end_year':2025, 'as_of':'2026-10-01', 'status':'completed', 'stage':'completed',
               'started_at':'2026-10-01', 'message':'Chưa thu đủ nguồn', 'result':result}
    item = job_issues([partial])[0]
    assert item['status'] == 'open' and item['category'] == 'collection'
    assert item['retry'] == {'action':'collect-dividends', 'ticker':'AAA', 'year':2023,
                             'end_year':2025, 'as_of':'2026-10-01'}
    assert item['pipeline'] != 'ssc_html_statements_v1'
    complete = {**partial, 'id':'b'*32, 'started_at':'2026-10-02',
                'result':{'supplementary_status':'complete', 'supplementary_market_status':'complete'}}
    for changed in [{'end_year':2024}, {'year':2024}, {'as_of':'2026-10-02'}, {'ticker':'BBB'}]:
        assert job_issues([partial, {**complete, **changed}])[0]['status'] == 'open'
    assert job_issues([partial, {**complete, 'result':result}])[-1]['status'] == 'open'
    assert job_issues([partial, complete])[0]['status'] == 'resolved'


def test_watch_refresh_failure_and_partial_catalog_are_visible_until_complete_retry():
    failed = {'id':'a'*32, 'action':'refresh-watch', 'ticker':'AAA', 'year':None,
              'status':'failed', 'stage':'refresh-watch', 'started_at':'2026-10-01'}
    partial = {**failed, 'id':'b'*32, 'status':'completed', 'started_at':'2026-10-02',
               'result':{'status':'incomplete'}}
    items = job_issues([failed, partial])
    assert len(items) == 2 and all(i['status'] == 'open' for i in items)
    assert all(i['retry'] == {'action':'refresh-watch', 'ticker':'AAA'} for i in items)
    complete = {**partial, 'id':'c'*32, 'started_at':'2026-10-03', 'result':{'status':'complete'}}
    assert all(i['status'] == 'resolved' for i in job_issues([failed, partial, complete]))


def test_approving_a_number_does_not_verify_the_report_context():
    r = report()
    r['metrics'][0].update(value='10', reason='unverified_report_context', review_status='approved',
                           evidence={'evidence':{'statement_key':'KQKD', 'row_code':'60'}})
    item = issue(report_issues(r), 'metric:' + r['metrics'][0]['metric_code'])
    assert item['status'] == 'open' and 'chưa được xác minh' in item['detail']


@pytest.mark.parametrize('kind', ['analysis', 'comparison'])
def test_main_analysis_cannot_accept_a_pdf_version_even_when_it_has_core_metrics(review_db, tmp_path, kind):
    from backend.api.service import ReportReader
    sessions, run_id, _ = review_db
    reader = ReportReader(sessions, tmp_path)
    with pytest.raises(ValueError, match='SSC'):
        reader.analyze([run_id], 'preview', kind)


def test_latest_view_keeps_source_families_and_history_never_discards_versions():
    first = {'run_id':1,'ticker':'AAA','scope':'consolidated','fiscal_year':2025,'pipeline':'ssc_html_statements_v1','created_at':'2026-10-01'}
    second = {**first,'run_id':2,'created_at':'2026-10-02'}
    pdf = {**first,'run_id':3,'pipeline':'pdf_financial_statements_v1'}
    assert {r['run_id'] for r in selected_runs([first,pdf,second],False)} == {2,3}
    assert len(selected_runs([first,pdf,second],True)) == 3



def source_run(run_id, pipeline, value, extracted=None, status='pending_review', year=2024):
    metric = {'metric_code': 'net_income_total', 'label': 'Lợi nhuận sau thuế', 'value': value,
              'extracted_value': value if extracted is None else extracted, 'review_status': status,
              'evidence': {'evidence': {'statement_key': 'KQKD', 'row_code': '60'}}}
    line = {'position': 18, 'code': '60', 'label': 'LNST', 'cells': [value or '']}
    return {'run_id': run_id, 'ticker': 'AAA', 'fiscal_year': year, 'scope': 'consolidated', 'pipeline': pipeline,
            'metrics': [metric], 'statements': [{'key': 'KQKD', 'metadata': {}, 'columns': [{'label': 'Năm nay'}], 'lines': [line]}]}


def test_cross_source_difference_flags_every_source_without_choosing_a_winner():
    ssc, pdf = source_run(25, 'ssc_html_statements_v1', '2809'), source_run(39, 'pdf_financial_statements_v1', '12020')
    items = cross_source_issues([ssc, pdf, source_run(70, 'rdp_json_statements_v1', None)])
    assert {i['run_id'] for i in items} == {25, 39}
    assert all(i['status'] == 'open' and i['category'] == 'cross_source' for i in items)
    flagged = next(i for i in items if i['run_id'] == 25)
    assert [s['value'] for s in flagged['sources']] == ['2809', '12020', None]
    assert flagged['targets'][0]['row_code'] == '60'


def test_cross_source_matching_values_or_one_source_raise_nothing_and_correction_resolves():
    assert cross_source_issues([source_run(1, 'ssc_html_statements_v1', '9'), source_run(2, 'pdf_financial_statements_v1', '9')]) == []
    assert cross_source_issues([source_run(1, 'ssc_html_statements_v1', '9'), source_run(2, 'ssc_html_statements_v1', '8')]) == []
    versions = cross_source_issues([source_run(1, 'ssc_html_statements_v1', '9'), source_run(2, 'ssc_html_statements_v1', '8'),
                                    source_run(3, 'pdf_financial_statements_v1', '9')])
    assert {i['run_id'] for i in versions} == {2, 3}
    assert cross_source_issues([source_run(1, 'ssc_html_statements_v1', '9'), source_run(2, 'pdf_financial_statements_v1', '8', year=2025)]) == []
    corrected = source_run(1, 'ssc_html_statements_v1', '12020', extracted='2809', status='approved')
    items = cross_source_issues([corrected, source_run(2, 'pdf_financial_statements_v1', '12020')])
    assert {i['status'] for i in items} == {'resolved'}

def test_persisted_failed_and_interrupted_jobs_survive_restart_with_corruption_visible(tmp_path):
    runner = JobRunner(SimpleNamespace(workspace=tmp_path), tmp_path/'profile.json', None)
    runner.save({'id':'a'*32,'action':'collect','ticker':'AAA','year':2025,'status':'running'})
    runner.save({'id':'b'*32,'action':'collect','ticker':'BBB','year':2025,'status':'failed'})
    broken = runner.root/('c'*32)/'status.json'
    broken.parent.mkdir(); broken.write_text('{bad json')
    runner.close()
    restarted = JobRunner(SimpleNamespace(workspace=tmp_path), tmp_path/'profile.json', None)
    try:
        jobs, warnings = restarted.history()
        assert {j['status'] for j in jobs} == {'failed','interrupted'}
        assert warnings and 'chưa đầy đủ' in warnings[0]
    finally:
        restarted.close()


@pytest.mark.parametrize('changed', [
    {'action':['collect']}, {'status':[]}, {'started_at':None}, {'year':[]}, {'result':[]},
    {'result':{'supplementary_market_status':[]}},
])
def test_malformed_status_fields_do_not_crash_the_issue_queue(tmp_path, changed):
    runner = JobRunner(SimpleNamespace(workspace=tmp_path), tmp_path/'profile.json', None)
    try:
        runner.save({'id':'a'*32, 'action':'collect', 'ticker':'AAA', 'year':2025,
                     'status':'failed', 'started_at':'2026-10-01', **changed})
        jobs, warnings = runner.history()
        assert not job_issues(jobs) and warnings and 'chưa đầy đủ' in warnings[0]
    finally:
        runner.close()


def test_api_exposes_explicit_history_and_resolution_scope_without_writes():
    calls = []
    reader = SimpleNamespace(data_issues=lambda jobs, **options: calls.append((jobs, options)) or {'items':[], 'counts':{'open':0,'resolved':0}})
    with TestClient(create_app(SimpleNamespace(), reader)) as client:
        response = client.get('/api/data-issues?include_history=true&include_resolved=true')
        assert response.status_code == 200
        assert response.json()['job_running'] is False
        assert response.json()['warnings']
    assert calls == [([], {'include_history':True,'include_resolved':True})]


from test_reviews import review_db


def test_queue_rechecks_after_review_and_reopens_on_rejection_without_mutating_source(review_db, tmp_path):
    from backend.api.service import ReportReader
    from backend.storage.models import Candidate
    from backend.storage.reviews import review_candidate
    sessions, run_id, ids = review_db
    reader = ReportReader(sessions, tmp_path)
    key = f'report:{run_id}:metric:cfo'
    assert next(i for i in reader.data_issues()['items'] if i['id'] == key)['status'] == 'open'
    saved = review_candidate(sessions, ids['cfo'], 'approved', 'Synthetic reviewer', 'Synthetic check', 0,
                             correction={'value':'123','reason':'Synthetic correction'})
    assert key not in {i['id'] for i in reader.data_issues()['items']}
    resolved = next(i for i in reader.data_issues(include_resolved=True)['items'] if i['id'] == key)
    assert resolved['status'] == 'resolved'
    review_candidate(sessions, ids['cfo'], 'rejected', 'Synthetic reviewer', 'Synthetic rejection', saved['id'])
    assert next(i for i in reader.data_issues()['items'] if i['id'] == key)['status'] == 'open'
    with sessions() as db:
        assert db.get(Candidate, ids['cfo']).value is None


def test_missing_cfo_operand_is_located_even_when_six_core_metrics_are_present():
    r = report()
    line = row(r, '09')
    line['cells'][0] = line['reviewed_cells'][0] = ''
    item = issue(report_issues(r), 'cfo-input:current:09')
    assert item['status'] == 'open' and 'không coi là số 0' in item['detail']
    assert len(item['targets']) == 1 and item['targets'][0]['raw_value'] == ''
    assert item['targets'][0]['row_position'] == line['position']
    assert item['review_target']['statement_key'] == 'LCTT-GT'
    line['reviewed_cells'][0] = '-20'
    assert issue(report_issues(r), 'cfo-input:current:09')['status'] == 'resolved'
    r['dataset_approved'] = False
    assert issue(report_issues(r), 'cfo-input:current:09')['status'] == 'open'


def test_a_missing_row_has_no_fabricated_position_and_keeps_the_right_table_hint():
    r = report()
    table = next(t for t in r['statements'] if t['key'] == 'LCTT-GT')
    table['lines'].remove(row(r,'09'))
    item = issue(report_issues(r), 'cfo-input:current:09')
    assert item['targets'] == [] and item['review_target'] == {'statement_key':'LCTT-GT'}
    assert item['status'] == 'open'
