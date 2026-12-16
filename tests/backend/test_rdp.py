"""Synthetic API contracts, separate from real collection artefacts."""
import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest
from test_dividend_history import pg

from backend.collection.rdp import RdpClient, TABLES, report_candidates
from backend.collection.models import CollectionError
from backend.extraction.rdp import parse_tables

CFG = {'base_url': 'https://source.invalid', 'hosts': ['source.invalid'], 'max_pages': 4}


def catalog(content, page=0, total=None, pages=1):
    return {'content': content, 'number': page, 'totalElements': len(content) if total is None else total, 'totalPages': pages}


def client_with(responses):
    client = RdpClient(CFG)
    client.get = lambda *a, **k: responses.pop(0)
    return client


def test_catalog_reads_every_page_and_rejects_repetition_or_changed_total():
    with client_with([catalog([{'companyId': 1}], total=2, pages=2),
                      catalog([{'companyId': 2}], page=1, total=2, pages=2)]) as client:
        assert len(client.pages('/companies')) == 2
    for second in [catalog([{'companyId': 1}], page=1, total=2, pages=2),
                   catalog([{'companyId': 2}], page=1, total=3, pages=2),
                   catalog([], page=1, total=2, pages=2)]:
        with client_with([catalog([{'companyId': 1}], total=2, pages=2), second]) as client:
            with pytest.raises(CollectionError): client.pages('/companies')


def test_fuzzy_company_filter_cannot_select_a_different_ticker():
    with client_with([catalog([{'companyId': 1, 'ticker': 'OTHER'}])]) as client:
        with pytest.raises(CollectionError, match='doanh nghiệp'): client.company('SYN')


def table_page(rows, total=2, pages=2):
    return {'baseYear': 2025, 'periods': ['2025'], 'totalRecords': total, 'totalPages': pages, 'rows': rows}


def row(code='r1', label='Tổng cộng tài sản', value='123456789012345678.0'):
    return {'rowCd': code, 'rowNameVi': label, 'rowTypeCd': 'V', 'values': {'2025': value}}


def test_financial_api_page_cap_requires_following_all_pages():
    with client_with([table_page([row()]), table_page([row('r2')])]) as client:
        result = client.financial_table(1, 'BCDKT', 2025)
    assert len(result['rows']) == 2 and result['pages_visited'] == 2
    with client_with([table_page([row()]), table_page([row()])]) as client:
        with pytest.raises(CollectionError, match='lặp'):client.financial_table(1, 'BCDKT', 2025)


@pytest.mark.parametrize('bad', [None, [], {'2024': 1}, {'2025': True}, {'2025': 'NaN'}, {'2025': 'not-a-number'}, {'2025': []}])
def test_financial_rows_do_not_invent_or_coerce_values(bad):
    r = row(); r['values'] = bad
    with client_with([table_page([r], total=1, pages=1)]) as client:
        with pytest.raises(CollectionError):client.financial_table(1, 'BCDKT', 2025)


def test_json_preserves_decimal_digits_and_saves_only_public_response(tmp_path):
    with RdpClient(CFG, tmp_path) as client:
        raw = b'{"data":{"amount":123456789012345678.25}}'
        client.raw = lambda path: (raw, 'https://source.invalid/data')
        assert client.get('/companies')['amount'] == '123456789012345678.25'
        artifact = client.artifacts[0]
        assert (tmp_path/artifact['path']).read_bytes() == raw
        assert artifact['sha256'] == hashlib.sha256(raw).hexdigest()


def test_session_uses_bounded_public_challenge_and_never_saves_token(tmp_path):
    challenge = {'id': 'synthetic', 'salt': 'test', 'mac': 'test', 'difficultyBits': 0, 'expiresAt': 9999999999999}
    calls = []
    with RdpClient(CFG, tmp_path) as client:
        def request(url, payload, **kwargs):
            calls.append((url, payload, kwargs))
            return json.dumps({'data': challenge if len(calls) == 1 else {'token': 'private-session', 'expiresAt': challenge['expiresAt']}}).encode(), url
        client.http.request = request
        client._session()
        assert calls[1][1]['counter'] == 0 and client.token == 'private-session'
        assert not list(tmp_path.iterdir())
    assert client.token is None


@pytest.mark.parametrize('bits', [-1, 23, True, '10'])
def test_changed_session_challenge_fails_without_unbounded_work(bits):
    with RdpClient(CFG) as client:
        client.http.request = lambda *a, **k: (json.dumps({'data': {'id':'x', 'salt':'x', 'mac':'x', 'expiresAt':1, 'difficultyBits':bits}}).encode(), '')
        with pytest.raises(CollectionError):client._session()


def test_annual_candidates_exclude_quarter_separate_and_negative_assurance():
    base = {'reportYear':2025, 'reportQuarter':5, 'titleVn':'Báo cáo tài chính Hợp nhất - Năm', 'summaryVn':'BCTC đã kiểm toán 2025'}
    assert report_candidates([base]) == [base]
    for field,value in [('reportQuarter',4), ('titleVn','Báo cáo tài chính Mẹ - Năm'),
                        ('summaryVn','BCTC chưa được kiểm toán 2025')]:
        assert report_candidates([{**base,field:value}]) == []


def test_parser_preserves_rdp_codes_precision_and_does_not_map_parent_profit_as_total():
    p = {'ticker':'SYN', 'fiscal_year':2025, 'scope':'consolidated', 'context':{'verified':False},
         'tables': {'BCDKT':{'statement_type':'balance_sheet','periods':['2025'], 'rows':[row()]},
                    'BCKQKD':{'statement_type':'income_statement','periods':['2025'],
                             'rows':[row('r2','19. Lợi nhuận sau thuế công ty mẹ','123')]}}}
    candidates, tables, summary = parse_tables(p)
    assert tables[0]['lines'][0]['code'] == 'r1'
    assert next(r for r in candidates if r['metric_code']=='total_assets')['value_vnd'] == '123456789012345678'
    assert next(r for r in candidates if r['metric_code']=='net_income_total')['value_vnd'] is None
    assert summary['validation_status'] == 'blocked_source_context'


def test_live_config_has_rdp_and_no_cafef_or_issuer_pdf_catalog():
    config=json.loads((Path(__file__).parents[2]/'config/report-sources.json').read_text())
    assert 'rdp' in config
    assert 'cafef' not in config
    assert not any('report_catalog' in v for v in config['sources'].values())


def test_rdp_approval_requires_operator_confirmation_and_keeps_source(pg, tmp_path):
    from types import SimpleNamespace
    from sqlalchemy import select
    from backend.collection import rdp
    from backend.storage.rdp import store_rdp
    from backend.storage.models import Candidate
    from backend.storage.reviews import review_candidate, approve_core_metrics, approve_report
    from backend.api.service import ReportReader
    from backend.dividends.financial import reported_basic_eps, outflow
    raw_root = tmp_path/'data/raw/rdp'
    raw_root.mkdir(parents=True)
    records = {
        'BCDKT': [row('r1', 'Tổng cộng tài sản', '100'), row('r2', 'Nợ phải trả', '40'),
                  row('r3', 'Tiền và các khoản tương đương tiền', '25'), row('r4', 'Vốn chủ sở hữu', '60')],
        'BCKQKD': [row('r5', 'Lợi nhuận sau thuế thu nhập doanh nghiệp', '14.25'),
                   row('r6', 'Tổng lợi nhuận kế toán trước thuế', '20'),
                   row('r7', 'Lãi cơ bản trên cổ phiếu(*)', '4')],
        'BCLCTT_GT': [row('r8', 'Lợi nhuận trước thuế', '20'),
                      row('r9', 'Lưu chuyển tiền thuần từ hoạt động kinh doanh', '12'),
                      row('r10', '6. Cổ tức, lợi nhuận đã trả cho chủ sở hữu', '-3')],
        'BCLCTT_TT': [row('r11', 'Lưu chuyển tiền thuần từ hoạt động kinh doanh', None)],
    }
    p = {'ticker':'SYN', 'fiscal_year':2025, 'scope':'consolidated', 'catalog_record': {'disclosureId': 123},
         'context':{'verified':False,'legal_name':'Synthetic Company','scope':'unknown'},
         'tables':{k:{'statement_type':v,'periods':['2025'],'rows':records[k]} for k,v in TABLES.items()}}
    raw = rdp.encode(p); sha=hashlib.sha256(raw).hexdigest()
    (raw_root/'payload.json').write_bytes(raw)
    source = {k:p[k] for k in ('ticker','fiscal_year','scope','context')}
    source.update(source_format='rdp_json_tables', acquisition_mode='automatic_rdp_catalog',
        context_status='unverified_table_filing_link', selected_record_id='rdp-123', path='data/raw/rdp/payload.json',sha256=sha,
        discovery={'complete':True}, collector_code_sha256=hashlib.sha256(Path(rdp.__file__).read_bytes()).hexdigest(),
        observation_path='data/raw/rdp', artifacts=[{'path':'payload.json','sha256':sha}])
    with pytest.raises(ValueError, match='mã công bố'):
        store_rdp(tmp_path, {**source, 'selected_record_id': 'rdp-124'}, SimpleNamespace(workspace=tmp_path), pg)
    identifier, _ = store_rdp(tmp_path,source,SimpleNamespace(workspace=tmp_path),pg)
    reader = ReportReader(pg,tmp_path)
    report=reader.report(identifier)
    assert report['pipeline']=='rdp_json_statements_v1' and len(report['statements'])==4
    assert report['context_status']=='unverified_table_filing_link'
    with pg() as db:
        candidates=db.scalars(select(Candidate).where(Candidate.extraction_run_id==identifier)).all()
        candidate=next(c for c in candidates if c.metric_code=='total_assets')
    with pytest.raises(ValueError,match='Chưa xác minh'):
        review_candidate(pg,candidate.id,'approved','Tester','Synthetic attempt',0)
    with pytest.raises(ValueError,match='Chưa xác minh'):
        approve_core_metrics(pg,identifier,'Tester','Synthetic attempt',{str(c.id):0 for c in candidates})
    revisions = {str(c.id): 0 for c in candidates}
    with pytest.raises(ValueError, match='xác nhận bảng RDP'):
        approve_report(pg, identifier, 'Tester', 'Chưa đối chiếu', revisions)
    with pytest.raises(ValueError, match='chênh lệch phép cộng'):
        approve_report(pg, identifier, 'Tester', 'Đối chiếu mẫu thử', revisions,
            corrections={str(candidate.id): {'value': '101', 'reason': 'Mẫu lỗi'},
                         str(next(c.id for c in candidates if c.metric_code == 'net_income_total')):
                             {'value': '14', 'reason': 'Mẫu sửa số'}},
            confirm_rdp_source=True)
    approved = approve_report(pg, identifier, 'Tester', 'Đối chiếu mẫu thử', revisions,
        cell_corrections=[{'statement_key': 'BCKQKD', 'row_position': 0, 'column_position': 0,
                           'value': '14', 'reason': 'Sửa theo chứng từ mẫu'}], confirm_rdp_source=True)
    report = reader.report(identifier)
    assert report['dataset_approved'] and reader.reports()[0]['dataset_approved']
    assert report['source']['context']['verified'] is False
    assert report['source']['operator_confirmation']['report_review_id'] == approved['id']
    assert report['source']['operator_confirmation']['source_sha256'] == sha
    assert report['processing']['cash_flow_method'] == 'indirect'
    assert report['processing']['period_checks'][0]['status'] == 'matched'
    assert reported_basic_eps(report, 'approved')['value'] == '4'
    assert outflow(report, 'distribution', 'approved')['value'] == '3'
    actual = reader.analyze([identifier], 'approved', 'analysis')['series'][0]['points'][0]['metrics']
    assert {code: cell['value'] for code, cell in actual.items()} == {
        'net_income_total': '14', 'cfo': '12', 'cash_equivalents': '25',
        'total_assets': '100', 'total_liabilities': '40', 'total_equity': '60'}
    proof = actual['net_income_total']['evidence']['evidence']
    assert (proof['statement_key'], proof['row_code']) == ('BCKQKD', 'r5')
    column, = proof['columns']
    assert (column['fiscal_year'], column['raw_value'], column['used_value']) == (2025, '14.25', '14')
    review_candidate(pg, candidate.id, 'rejected', 'Tester', 'Mở lại đối chiếu', approved['candidate_revisions'][str(candidate.id)])
    assert not reader.report(identifier)['dataset_approved']
    with pytest.raises(ValueError, match='đã xác minh'):
        reader.analyze([identifier], 'approved', 'analysis')
    (raw_root/'payload.json').write_bytes(b'changed')
    with pytest.raises(ValueError,match='Hash'):
        store_rdp(tmp_path,source,SimpleNamespace(workspace=tmp_path),pg)


def test_official_dividend_policy_does_not_allow_fabricated_ex_date(pg, tmp_path):
    from test_market_events import official_source
    from backend.collection.html import Document
    from backend.extraction.dividends import parse_notice
    from backend.dividends.sources import dividend_source_policy
    from backend.storage.dividends import store_collection
    raw,ref=official_source(tmp_path)
    notice=parse_notice(Document(raw).root,'SYN')
    p={'ticker':'SYN','start_year':2025,'end_year':2025,'as_of':'2026-10-20',
       'catalog_complete':True,'pages_visited':1,'expected_pages':1,'provenance':[ref],
       'data_source_policy':dividend_source_policy(), 'notices':[{**notice,'notice_id':'1','source':ref}]}
    assert store_collection(p,tmp_path,pg)>0
    p['notices'][0]['ex_date']='2025-06-19'
    with pytest.raises(ValueError,match='không khớp chứng từ'):
        store_collection(p,tmp_path,pg)


def test_disclosure_missing_publication_date_is_not_replaced_with_submission_date():
    from backend.collection.rdp_disclosures import catalog_record
    r=catalog_record({'disclosureId':1,'ticker':'SYN','approvalDate':None,'submissionDate':'2025-01-01'})
    assert r['cells'][6]==''


def test_imported_annual_titles_require_matching_fiscal_year():
    row={'reportQuarter':5,'reportYear':2023,'titleVn':'Báo cáo tài chính hợp nhất năm 2023','summaryVn':'Đã kiểm toán'}
    assert report_candidates([row])==[row]
    assert report_candidates([{**row,'reportYear':2024}])==[]
    assert report_candidates([{**row,'titleVn':'Báo cáo tài chính hợp nhất quý 4 năm 2023'}])==[]


@pytest.mark.parametrize('bad_date', [None, 'invalid-date'])
def test_policy_catalog_keeps_processing_after_a_record_without_publication_date(tmp_path, monkeypatch, bad_date):
    from backend.collection import rdp_disclosures, disclosures, disclosure_evidence
    monkeypatch.setattr(disclosures, 'missing_policy_years', lambda payload:[2025])
    monkeypatch.setattr(disclosure_evidence, 'inspect_disclosures', lambda payload, workspace:payload.update(disclosure_evidence={}))
    known={'disclosureId':2,'ticker':'SYN','companyName':'Synthetic Company', 'titleVn':'Nghị quyết ĐHĐCĐ thường niên',
           'summaryVn':'Nghị quyết đại hội đồng cổ đông', 'approvalDate':'2025-04-01'}
    class Client:
        def __init__(self,config,observation):self.observation=observation;self.artifacts=[]
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def disclosures(self,ticker,category):
            return [{**known,'disclosureId':1,'approvalDate':bad_date},known] if category=='PERIODIC_OTHER' else []
        def get(self,path):
            detail={'id':2,'companyNameVi':'Synthetic Company','attachments':[]}
            raw=json.dumps({'data':detail}).encode();self.observation.mkdir(parents=True,exist_ok=True)
            (self.observation/'detail.json').write_bytes(raw)
            self.artifacts.append({'path':'detail.json','url':'https://source.invalid/detail','sha256':hashlib.sha256(raw).hexdigest()})
            return detail
    monkeypatch.setattr(rdp_disclosures,'RdpClient',Client)
    p={'ticker':'SYN','start_year':2025,'as_of':'2026-01-01','provenance':[]}
    result=rdp_disclosures.collect_disclosures('SYN',2025,'2026-01-01',{'rdp':CFG},tmp_path,payload=p)
    assert [d['document_id'] for d in result['documents']]==['rdp-2']
    assert {e['reason'] for e in result['errors']}=={'unresolved_disclosure_date','missing_attachment'}
    assert result['status']=='incomplete'


@pytest.mark.parametrize('raw', [b'not-json', b'[]', b'{"data":null}', b'{"data":[]}'])
def test_malformed_api_envelope_is_a_collection_error(raw):
    with RdpClient(CFG) as client:
        client.raw = lambda path: (raw, 'https://source.invalid/data')
        with pytest.raises(CollectionError) as error:
            client.get('/companies')
        assert error.value.code == 'rdp_response_changed'


@pytest.mark.parametrize('bad', [None, [], {'rowCd': []}, {'rowCd': 'r1', 'rowNameVi': [], 'values': {}}])
def test_malformed_table_rows_fail_with_source_error(bad):
    with client_with([table_page([bad], total=1, pages=1)]) as client:
        with pytest.raises(CollectionError):
            client.financial_table(1, 'BCDKT', 2025)


@pytest.mark.parametrize('periods', [['2024'], [['2025']], [2025], ['invalid']])
def test_financial_table_requires_valid_requested_period(periods):
    page = table_page([row()], total=1, pages=1)
    page['periods'] = periods
    with client_with([page]) as client:
        with pytest.raises(CollectionError):
            client.financial_table(1, 'BCDKT', 2025)


@pytest.mark.parametrize('expiry', [True, 0, float('inf'), float('nan')])
def test_session_rejects_invalid_or_expired_credentials(expiry):
    challenge = {'id': 'test', 'salt': 'test', 'mac': 'test', 'difficultyBits': 0, 'expiresAt': 9999999999999}
    responses = [{'data': challenge}, {'data': {'token': 'secret', 'expiresAt': expiry}}]
    with RdpClient(CFG) as client:
        client.http.request = lambda *a, **k: (json.dumps(responses.pop(0)).encode(), '')
        with pytest.raises(CollectionError) as error:
            client._session()
        assert error.value.code == 'rdp_session_changed'
        assert client.token is None


def test_equity_distinguishes_section_d_from_its_smaller_subtotal():
    section = {**row('r7', 'D.VỐN CHỦ SỞ HỮU', '150'), 'rowTypeCd': 'F'}
    subtotal = {**row('r8', 'I. Vốn chủ sở hữu', '140'), 'rowTypeCd': 'F'}
    payload = {'fiscal_year': 2025, 'ticker': 'SYN', 'context': {}, 'scope': 'consolidated',
               'tables': {'BCDKT': {'statement_type': 'balance_sheet', 'periods': ['2025'],
                                    'rows': [subtotal, section]}}}
    def equity():
        return next(m for m in parse_tables(payload)[0] if m['metric_code'] == 'total_equity')
    assert equity()['value_vnd'] == '150'
    payload['tables']['BCDKT']['rows'].append({**section, 'rowCd': 'r9'})
    assert equity()['value_vnd'] is None
