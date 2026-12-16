"""Nghiệp vụ UC5 trên dữ liệu giả định và nguồn thu thật; không tự duyệt doanh nghiệp thật."""
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.collection.html import Document
from backend.collection.vsdc import article_links, page_numbers, VSDCError
from backend.extraction.dividends import parse_notice
from backend.dividends.history import analyze_history
from backend.storage.dividends import validate_resolution, store_collection, read_collection, review_collection, digest
from backend.api.app import create_app
from backend.storage.reviews import ReviewConflict


def html(purpose='Trả cổ tức năm 2025 bằng tiền', text='01 cổ phiếu được nhận 1.000 đồng', ticker='SYN'):
    return Document(f'''<h3 class="title-category">{ticker}: {purpose}</h3>
    <div class="time-newstcph">Cập nhật ngày 01/06/2026 - 10:00:00</div>
    <div class="content-category"><div class="row"><div class="item-info">Mã chứng khoán:</div><div class="item-info">{ticker}</div></div>
    <div class="row"><div class="item-info">Lý do mục đích:</div><div class="item-info">{purpose}</div></div>
    <p>Mệnh giá: 10.000 đồng</p><p>Ngày đăng ký cuối cùng: 20/06/2026</p><p>{text}</p><p>Ngày thanh toán: 15/07/2026</p></div>
    <div>Tin cùng tổ chức 1 cổ phiếu nhận 9.999 đồng năm 2024</div>''').root


def notice(identifier='1', year=2025, dps='1000', record='2026-06-20'):
    return {'notice_id':identifier,'ticker':'SYN','kind':'cash_dividend','title':'Synthetic cash',
            'published_date':'2026-06-01','record_date':record,'components':[{'profit_year':year,'dps_vnd':dps}],
            'source':{'url':'https://example.invalid/notice','sha256':'a'*64},'reasons':[], 'parse_status':'parsed'}


def ledger(notices=None, approved=False):
    payload={'ticker':'SYN','start_year':2024,'end_year':2025,'as_of':'2026-10-17',
             'catalog_complete':True,'pages_visited':1,'expected_pages':1,'catalog_count':1,
             'security_url':'https://example.invalid/security','retrieved_at':'2026-10-17T00:00:00Z',
             'notices':notices if notices is not None else [notice()]}
    review={'id':1,'decision':'approved','reviewer':'Synthetic tester','reason':'Synthetic review',
            'resolution':{'complete_years':[2024,2025], 'basis_complete':True}} if approved else None
    return {'id':1,'sha256':digest(payload),'payload':payload,'review':review,'review_revision':1 if approved else 0}


def year_output(entry=None, mode='preview', eps=None, reference=None):
    return analyze_history(entry or ledger(),[2025],mode,eps,reference=reference)['years'][0]


def test_notice_parser_uses_only_main_article_and_keeps_scheduled_status():
    n=parse_notice(html(),'SYN')
    assert n['total_dps_vnd']=='1000'
    assert n['components'][0]['profit_year']==2025
    assert n['record_date']=='2026-06-20'
    assert n['scheduled_payment_date']=='2026-07-15'
    assert n['payment_status']=='scheduled' and n['confirmed_paid_at'] is None
    assert n['parse_status']=='parsed'


@pytest.mark.parametrize(('percent', 'amount', 'valid'), [('10', '1.000', True),
    ('12,5', '1.250', True), ('10', '2.000', False)])
def test_cash_ratio_and_amount_must_agree_on_same_source_line(percent, amount, valid):
    n = parse_notice(html(text=f'Tỷ lệ thực hiện: {percent}% (01 cổ phiếu được nhận {amount} đồng)'), 'SYN')
    assert ('cash_ratio_amount_mismatch' not in n['reasons']) is valid


@pytest.mark.parametrize('second_dps', ['1000', '2000'])
def test_same_record_date_and_profit_year_are_not_silently_counted_twice(second_dps):
    data = ledger([notice(), notice('2', dps=second_dps)])
    output = year_output(data)
    assert output['known_dps']['value'] is None
    assert output['known_dps']['reason'] == 'conflicting_cash_notices'
    assert output['conflicting_notices'] == ['1', '2']


def test_same_record_date_different_profit_years_are_separate_components():
    data = ledger([notice(), notice('2', year=2024, dps='350')])
    output = analyze_history(data, [2024, 2025], 'preview')
    assert [y['known_dps']['value'] for y in output['years']] == ['350', '1000']


def test_mixed_year_cash_components_reconcile():
    n=parse_notice(html('Trả cổ tức còn lại năm 2024 và tạm ứng đợt 1/2025 bằng tiền',
      '1 cổ phiếu nhận 2.850 đồng<br>+ Cổ tức năm 2024: 1 cổ phiếu nhận 350 đồng<br>+ Tạm ứng đợt 1/2025: 1 cổ phiếu nhận 2.500 đồng'),'SYN')
    assert [(c['profit_year'],c['dps_vnd']) for c in n['components']]==[(2024,'350'),(2025,'2500')]
    assert n['reasons']==[]


def test_percent_components_use_par_and_check_sum():
    n=parse_notice(html('Cổ tức năm 2024 và tạm ứng năm 2025 bằng tiền',
      '01 cổ phiếu được nhận 2.450 đồng<br>(bao gồm cổ tức năm 2024 là 9,5% và tạm ứng cổ tức năm 2025 là 15%)'),'SYN')
    assert [c['dps_vnd'] for c in n['components']]==['950','1500']
    assert 'unresolved_profit_year_components' not in n['reasons']


@pytest.mark.parametrize('text', ['1 cổ phiếu nhận 3.000 đồng<br>Cổ tức năm 2024: 1 cổ phiếu nhận 350 đồng<br>Tạm ứng đợt 1/2025: 1 cổ phiếu nhận 2.500 đồng',
                                 'Thông báo không có số tiền'])
def test_unreconciled_or_missing_dps_is_not_promoted(text):
    n=parse_notice(html('Cổ tức năm 2024 và tạm ứng đợt 1/2025 bằng tiền',text),'SYN')
    assert 'unresolved_profit_year_components' in n['reasons']


@pytest.mark.parametrize(('text','factor'), [('Tỷ lệ thực hiện: 20:3','1.15'),
 ('Tỷ lệ thực hiện: 10% (cổ đông sở hữu 100 cổ phiếu được nhận 10 cổ phiếu mới)','1.1')])
def test_free_shares_ratio_is_additional_not_old_divided_by_new(text,factor):
    n=parse_notice(html('Trả cổ tức năm 2025 bằng cổ phiếu',text),'SYN')
    assert n['kind']=='free_share_issue'
    assert n['share_ratio']['factor']==factor
    assert n['basis_effective_date'] is None
    assert 'missing_confirmed_basis_effective_date' in n['reasons']


def test_exact_ticker_and_required_structure():
    with pytest.raises(ValueError): parse_notice(html(ticker='OTHER'),'SYN')
    with pytest.raises(ValueError): parse_notice(Document('<h3>wrong page</h3>').root,'SYN')


def test_catalog_links_preserve_dates_and_canonical_ids():
    root=Document('''<ul><li><a href="/vi/ad1/123">SYN: Cổ tức</a><div class="time-news">Cập nhật ngày 2/6/2026</div></li></ul>
                  <button onclick="changePage_TCDK(3)"></button>''').root
    assert article_links(root)==[{'notice_id':'123','title':'SYN: Cổ tức','catalog_date':'2026-06-02','url_path':'/vi/ad1/123'}]
    assert page_numbers(root)==3
    with pytest.raises(VSDCError): page_numbers(Document('<div>missing</div>').root)


def test_unreviewed_known_total_is_not_complete_annual_or_zero():
    before=ledger(); original=deepcopy(before)
    p=year_output(before)
    assert p['known_dps']['value']=='1000'
    assert p['annual_dps']['value'] is None
    assert p['annual_dps']['reason']=='annual_coverage_not_confirmed'
    assert year_output(ledger([]))['known_dps']['reason']=='no_cash_notice_not_zero'
    assert year_output(before, mode='approved')['known_dps']['reason']=='not_approved'
    assert before==original


def test_rejected_ledger_cannot_be_used_in_preview():
    l=ledger(approved=True);l['review']['decision']='rejected'
    assert year_output(l)['known_dps']['reason']=='rejected'


def test_preview_reads_observed_data_without_inventing_annual_or_share_basis():
    entry = ledger([notice(year=2024, dps='800', record='2025-06-20'), notice('2')])
    original = deepcopy(entry)
    output = analyze_history(entry, [2024, 2025], 'preview',
                             {2024: result_eps('400'), 2025: result_eps('500')})
    for year in output['years']:
        assert year['known_dps']['value'] is not None
        assert year['basic_eps']['value'] is not None
        for field in ['annual_dps', 'payout_percent']:
            assert year[field]['value'] is None
        assert not year['coverage_confirmed']
        assert year['basis_chain'] == []
    assert output['years'][1]['changes']['growth']['value'] is None
    # Đợt mốc luôn cùng cơ sở với chính nó; không cần đoán hệ số cho ESOP
    # hay tự xác nhận độ đầy đủ của các năm khác.
    assert output['years'][1]['reference_dps']['value'] == '1000'
    assert output['years'][1]['reference_dps']['basis_method'] == 'same_entitlement_basis'
    assert entry == original and entry['review'] is None
    official = analyze_history(entry, [2024, 2025], 'approved')
    assert all(y['annual_dps']['value'] is None for y in official['years'])


def test_empty_event_list_never_substitutes_for_basis_or_eps_basis_evidence():
    entry = ledger(approved=True)
    entry['review']['resolution']['basis_complete'] = False
    output = year_output(entry, eps={2025: result_eps('500')}, reference='2026-10-17')
    assert output['reference_dps']['value'] is None
    assert output['reference_dps']['reason'] == 'share_basis_not_confirmed'
    assert output['basis_chain'] == []
    entry['review']['resolution']['basis_complete'] = True
    output = year_output(entry, eps={2025: result_eps('500')}, reference='2026-10-17')
    assert output['reference_dps']['value'] == '1000'
    assert output['payout_percent']['reason'] == 'missing_confirmed_eps_basis'
    entry['review']['resolution']['eps_basis_dates'] = {'2025': entry['payload']['as_of']}
    output = year_output(entry, eps={2025: result_eps('500')}, reference='2026-10-17')
    assert output['payout_percent']['value'] is None
    assert output['payout_percent']['reason'] == 'missing_confirmed_eps_basis'


def result_eps(value):
    return {'value': value, 'reason': None}


@pytest.mark.parametrize('eps, reason', [(None, 'missing_basic_eps'), ('0', 'nonpositive_denominator'), ('-1', 'nonpositive_denominator')])
def test_preview_does_not_invent_eps_or_ignore_nonpositive_denominator(eps, reason):
    entry = ledger(approved=True)
    entry['review']['resolution']['eps_basis_dates'] = {'2025': entry['payload']['as_of']}
    earnings = {2025: result_eps(eps)} if eps is not None else {}
    assert year_output(entry, eps=earnings)['payout_percent']['reason'] == reason


def test_preview_still_requires_real_share_event_dates_for_adjustment():
    stock = {'notice_id': '2', 'kind': 'free_share_issue', 'published_date': '2026-07-01',
             'share_ratio': {'factor': '1.2'}, 'reasons': [], 'parse_status': 'needs_resolution'}
    output = year_output(ledger([notice(), stock], approved=True), eps={2025: result_eps('500')})
    assert output['known_dps']['value'] == '1000'
    assert output['reference_dps']['value'] == '1000'  # Later event is outside the default reference interval.
    output = year_output(ledger([notice(), stock], approved=True), reference='2026-10-17')
    assert output['reference_dps']['reason'] == 'unresolved_share_basis_event'
    assert output['payout_percent']['value'] is None


def test_legacy_eps_date_does_not_prove_alignment_even_with_share_events():
    stock = {'notice_id': '2', 'kind': 'free_share_issue', 'published_date': '2026-05-01',
             'share_ratio': {'factor': '1.2'}, 'reasons': [], 'parse_status': 'needs_resolution'}
    entry = ledger([notice(), stock], approved=True)
    entry['review']['resolution']['basis_events'] = {'2': {'effective_date': '2026-08-01', 'evidence_notice_id': '2'}}
    entry['review']['resolution']['eps_basis_dates'] = {'2025': '2026-06-01'}
    assert year_output(entry, eps={2025: result_eps('500')})['payout_percent']['reason'] == 'missing_confirmed_eps_basis'


def test_annual_growth_requires_previous_year_and_compatible_reference_basis():
    l=ledger([notice(year=2024,dps='800',record='2025-06-20'),notice('2')],approved=True)
    output=analyze_history(l,[2024,2025],'approved')
    assert output['years'][1]['changes']['growth']['value']=='25.00'
    assert output['years'][0]['changes']['growth']['value'] is None
    assert analyze_history(l,[2023,2025],'approved')['years'][1]['changes']['growth']['value'] is None


def test_legacy_date_cannot_unlock_payout_or_bypass_invalid_eps():
    l=ledger(approved=True)
    assert year_output(l,mode='approved',eps={2025:{'value':'500','reason':None}})['payout_percent']['reason']=='missing_confirmed_eps_basis'
    l['review']['resolution']['eps_basis_dates']={'2025':'2026-10-17'}
    assert year_output(l,eps={2025:{'value':'500','reason':None}})['payout_percent']['value'] is None
    for eps in ['0','-10']:
        assert year_output(l,eps={2025:{'value':eps,'reason':None}})['payout_percent']['reason']=='nonpositive_denominator'


def test_reference_dps_factor_chain_and_no_double_count_of_registration():
    cash=notice(record='2025-01-10')
    stock={'notice_id':'2','kind':'free_share_issue','published_date':'2025-01-01','record_date':'2025-01-20',
           'share_ratio':{'factor':'1.2'}, 'reasons':[], 'parse_status':'needs_resolution'}
    registration={'notice_id':'3','kind':'share_credit','published_date':'2025-02-01','record_date':'2025-01-20',
                  'credit_date':'2025-02-01','reasons':[], 'parse_status':'needs_resolution'}
    l=ledger([cash,stock,registration],approved=True)
    l['review']['resolution']['basis_events']={'2':{'effective_date':'2025-01-19','evidence_notice_id':'3','date_kind':'ex_date'}}
    p=year_output(l, reference='2025-04-01')
    assert Decimal(p['reference_dps']['value'])*Decimal('1.2')==Decimal('1000.000000000000000000000000')
    assert p['basis_chain'][0]['chain']==['2']
    del l['review']['resolution']['basis_events']
    assert year_output(l, reference='2025-04-01')['reference_dps']['reason']=='unresolved_share_basis_event'


def test_nominal_annual_total_is_independent_from_reference_adjustments():
    stock={'notice_id':'3','kind':'free_share_issue','published_date':'2025-01-01','record_date':'2025-01-20',
           'share_ratio':{'factor':'2'},'reasons':[],'parse_status':'needs_resolution'}
    l=ledger([notice(record='2025-01-10'),notice('2',record='2025-04-01'),stock],approved=True)
    l['payload']['notices'][1]['ex_date'] = '2025-03-31'
    l['review']['resolution']['basis_events']={'3':{'effective_date':'2025-01-19','evidence_notice_id':'3','date_kind':'ex_date'}}
    p=year_output(l)
    assert p['annual_dps']['value']=='2000'
    assert p['reference_dps']['value']=='1500'


def test_amendment_not_double_counted_and_cancel_removes_target():
    am={'notice_id':'2','kind':'amendment','published_date':'2026-06-10','reference_dates':['2026-06-01'],
        'components':[],'reasons':['unresolved_amendment'],'parse_status':'needs_resolution'}
    l=ledger([notice(),am],approved=True)
    assert year_output(l)['known_dps']['reason']=='unresolved_amendment'
    l['review']['resolution']['amendments']={'2':{'target_id':'1','action':'metadata_only'}}
    assert year_output(l)['annual_dps']['value']=='1000'
    l['review']['resolution']['amendments']['2']['action']='cancel'
    assert year_output(l)['known_dps']['reason']=='no_cash_notice_not_zero'


@pytest.mark.parametrize('bad',[{'complete_years':[2030]}, {'basis_complete':'yes'}, {'basis_events':[]},
 {'amendments':{'unknown':{'target_id':'1','action':'cancel'}}}, {'extra':True},
 {'eps_basis_dates':{'2025':'2030-01-01'}}, {'complete_years':[2025], 'eps_basis_dates':{'2025':'2026-10-17'}}])
def test_review_resolution_rejects_unsupported_or_unbacked_assertions(bad):
    with pytest.raises((ValueError,TypeError)): validate_resolution(ledger()['payload'],bad)


def test_live_collected_sources_can_be_reparsed_without_changing_financial_reviews():
    from backend.settings import load_settings
    from backend.storage.database import Database
    from backend.api.service import ReportReader
    s=load_settings(Path(__file__).resolve().parents[2]/'config/pipeline.json')
    if not s.database_env.exists(): pytest.skip('No local PostgreSQL')
    with Database.from_env_file(s.database_env) as database:
        reader=ReportReader(database.sessions,s.workspace)
        before=reader.reports()
        for ticker in ['VNM','HPG']:
            with database.sessions() as db:
                l=read_collection(db,ticker)
            if l is None: pytest.skip('No live VSDC data collected')
            assert l['payload']['catalog_complete']
            for n in l['payload']['notices']:
                ref=n['source'];raw=(s.workspace/ref['path']).read_bytes()
                import hashlib
                assert hashlib.sha256(raw).hexdigest()==ref['sha256']
                parsed=parse_notice(Document(raw).root,ticker)
                # Parser mới có thể bổ sung công thức có nguồn. So sánh riêng
                # các dữ kiện tài chính đã lưu, không đòi metadata mới bằng bản cũ.
                assert [{k: v for k, v in c.items() if k != 'calculation'} for c in parsed['components']] == [
                    {k: v for k, v in c.items() if k != 'calculation'} for c in n['components']]
                for component in parsed['components']:
                    if component.get('calculation'):
                        assert component['calculation']['value'] == component['dps_vnd']
                        assert component['calculation']['formula'] == 'cash_percent * par_value_vnd / 100'
                assert parsed['reasons']==n['reasons']
        assert reader.reports()==before


@pytest.fixture
def pg():
    from uuid import uuid4
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from backend.settings import load_settings
    from backend.storage.database import Database
    from backend.storage.migrate import upgrade_schema
    s=load_settings(Path(__file__).resolve().parents[2]/'config/pipeline.json')
    if not s.database_env.exists(): pytest.skip('No local PostgreSQL')
    database=Database.from_env_file(s.database_env)
    name='dividend_test_'+uuid4().hex
    with database.engine.begin() as connection: connection.execute(text('CREATE SCHEMA '+name))
    engine=create_engine(database.engine.url,connect_args={'options':'-csearch_path='+name})
    upgrade_schema(engine)
    try: yield sessionmaker(engine,expire_on_commit=False)
    finally:
        engine.dispose()
        with database.engine.begin() as connection: connection.execute(text('DROP SCHEMA '+name+' CASCADE'))
        database.engine.dispose()


def source_payload(tmp_path):
    import hashlib
    raw=b'<html>synthetic source; not a real company</html>'
    sha=hashlib.sha256(raw).hexdigest()
    path=tmp_path/'data/raw/vsdc'/f'{sha}.html';path.parent.mkdir(parents=True);path.write_bytes(raw)
    p=ledger()['payload']
    p['provenance']=[{'path':str(path.relative_to(tmp_path)),'sha256':sha,
                      'url':'https://example.invalid/notice'}]
    p['notices'][0]['source'] = {'url': 'https://example.invalid/notice', 'sha256': sha}
    return p, path


def test_reparse_keeps_historical_cafef_provenance_without_inheriting_review(pg, tmp_path):
    from test_market_events import official_source, historical_payload
    from backend.storage.dividends import reparse_collection
    raw, ref = official_source(tmp_path)
    p = ledger()['payload']
    parsed = parse_notice(Document(raw).root, 'SYN')
    p.update(provenance=[ref], notices=[{**parsed, 'notice_id':'1', 'source':ref}])
    historical_payload(tmp_path, p)
    old_id = store_collection(p, tmp_path, pg)
    review_collection(pg, old_id, 0, 'approved', 'Tester', 'Synthetic review', {})
    new_id = reparse_collection(pg, old_id, tmp_path)
    with pg() as db:
        old = read_collection(db, 'SYN', old_id)
        new = read_collection(db, 'SYN', new_id)
    assert new_id != old_id
    assert new['payload']['notices'][0]['ex_date_source']['provider'] == 'cafef'
    assert new['review'] is None and old['review']['decision'] == 'approved'
    assert old['payload'] == p
    assert new['payload']['data_source_policy']['mode'] == 'fixed_field_sources'


def test_storage_idempotent_hash_check_review_conflicts_and_history(pg,tmp_path):
    p,path=source_payload(tmp_path)
    identifier=store_collection(p,tmp_path,pg)
    assert store_collection(p,tmp_path,pg)==identifier
    with pg() as db: assert read_collection(db,'SYN')['payload']==p
    review=review_collection(pg,identifier,0,'approved','Tester','Synthetic checks',{'complete_years':[2025],'basis_complete':True})
    with pytest.raises(ReviewConflict): review_collection(pg,identifier,0,'approved','Tester','Old revision',{})
    latest=review_collection(pg,identifier,review['id'],'rejected','Tester','Synthetic rejection',{})
    with pg() as db:
        l=read_collection(db,'SYN')
        assert l['review_revision']==latest['id'] and l['payload']==p
    path.write_bytes(b'tampered')
    with pytest.raises(ValueError,match='hash'): store_collection(p,tmp_path,pg)


def test_approved_resolution_does_not_hide_unparsed_cash(pg,tmp_path):
    p,_=source_payload(tmp_path);p['notices'][0]['reasons']=['unresolved_profit_year_components']
    identifier=store_collection(p,tmp_path,pg)
    with pytest.raises(ValueError,match='chưa trích đủ'):
        review_collection(pg,identifier,0,'approved','Tester','Must not approve',{})
    with pg() as db: assert read_collection(db,'SYN')['review_revision']==0


def test_review_rejects_duplicate_cash_and_returns_shared_year_summary(pg, tmp_path):
    p, _ = source_payload(tmp_path)
    other = notice('2')
    other['source'] = {**p['notices'][0]['source'], 'url': 'https://example.invalid/notice-2'}
    p['provenance'].append({**p['provenance'][0], 'url': other['source']['url']})
    p['notices'].append(other)
    identifier = store_collection(p, tmp_path, pg)
    with pg() as db:
        saved = read_collection(db, 'SYN', identifier)
    year = next(y for y in saved['review_summary'] if y['year'] == 2025)
    assert year['known_dps']['reason'] == 'conflicting_cash_notices'
    assert year['unresolved_notices'] == ['1', '2']
    assert saved['payload'] == p
    with pytest.raises(ValueError, match='trùng/mâu thuẫn'):
        review_collection(pg, identifier, 0, 'approved', 'Tester', 'Synthetic only', {})
    with pg() as db:
        assert read_collection(db, 'SYN', identifier)['review_revision'] == 0


@pytest.mark.parametrize('with_installments', [False, True])
def test_api_save_replay_download_and_stale_snapshot(pg,tmp_path,with_installments):
    from backend.dividends import analyze_dividends
    from test_dividends import report, eps_report
    source = ledger(approved=True) if with_installments else None
    if source:
        source['review']['resolution'].update(workflow_version=2, complete_years=[], annual_cash_policies={})
    selected = eps_report() if with_installments else report()
    class Reader:
        sessions=pg
        workspace=tmp_path
        def analyze(self,**kwargs):
            return analyze_dividends([selected],mode=kwargs['mode'],ledger=source)
    analysis=analyze_dividends([selected],ledger=source)
    if with_installments:
        row = analysis['history']['years'][0]
        assert row['payout_percent']['value'] == '200'
        assert row['payout_percent']['calculation_scope'] == 'announced_installments'
        assert row['annual_dps']['value'] is None
    body={'selection':{'kind':'dividend','mode':'approved','run_ids':[1]},'expected_snapshot':analysis['snapshot_id'],
          'note':'Synthetic test note, not a company conclusion'}
    with TestClient(create_app(None,Reader())) as client:
        response=client.post('/api/dividend-analyses',json=body)
        assert response.status_code==201,response.text
        identifier=response.json()['id']
        output=client.get(f'/api/dividend-analyses/{identifier}').json()
        assert output=={'analysis':analysis,'user_note':body['note'],
                        'compatibility': {'requires_recalculation': False, 'reason': None}}
        download=client.get(f'/api/dividend-analyses/{identifier}?download=true')
        assert download.headers['content-disposition'].startswith('attachment;')
        assert download.json()==output
        assert client.get('/api/dividend-analyses?ticker=SYN').json()['analyses'][0]['id']==identifier
        body['expected_snapshot']='0'*64
        assert client.post('/api/dividend-analyses',json=body).status_code==409
        assert len(client.get('/api/dividend-analyses?ticker=SYN').json()['analyses'])==1


def test_source_endpoint_plaintext_hash_and_collection_membership(pg,tmp_path):
    p,path=source_payload(tmp_path)
    identifier=store_collection(p,tmp_path,pg)
    class Reader:
        sessions=pg
        workspace=tmp_path
    with TestClient(create_app(None,Reader())) as client:
        ref=p['provenance'][0]
        route=f'/api/dividend-collections/{identifier}/sources/{ref["sha256"]}'
        response=client.get(route)
        assert response.status_code==200 and response.headers['content-type'].startswith('text/plain')
        assert response.content==path.read_bytes()
        assert client.get(f'/api/dividend-collections/{identifier}/sources/'+('0'*64)).status_code==404
        path.write_bytes(b'tampered')
        assert client.get(route).status_code==409


def test_canceled_share_event_is_removed_from_reference_chain():
    stock={'notice_id':'2','kind':'free_share_issue','published_date':'2026-06-01','record_date':'2026-06-25',
           'share_ratio':{'factor':'2'},'reasons':[],'parse_status':'needs_resolution'}
    am={'notice_id':'3','kind':'amendment','published_date':'2026-06-02','reference_dates':['2026-06-01'],
        'reasons':[],'parse_status':'needs_resolution'}
    l=ledger([notice(),stock,am],approved=True)
    l['review']['resolution']['amendments']={'3':{'target_id':'2','action':'cancel'}}
    assert year_output(l)['reference_dps']['value']=='1000'
    assert year_output(l)['reference_dps']['basis_method']=='same_entitlement_basis'
    assert year_output(l, reference='2026-10-17')['basis_chain'][0]['chain']==[]


def test_basis_date_must_exist_in_referenced_source():
    stock={'notice_id':'2','kind':'free_share_issue','published_date':'2026-06-01','record_date':'2026-06-20',
           'share_ratio':{'factor':'2'},'source_text':'Ngày giao dịch chính thức: 30/06/2026'}
    p=ledger([notice(),stock])['payload']
    good={'basis_complete':True,'basis_events':{'2':{'effective_date':'2026-06-30','evidence_notice_id':'2'}}}
    validate_resolution(p,good)
    good['basis_events']['2']['effective_date']='2026-07-01'
    with pytest.raises(ValueError,match='chưa xuất hiện'): validate_resolution(p,good)


def test_collection_discovery_rejects_repeated_pages_and_does_not_guess_notice_url(monkeypatch,tmp_path):
    import backend.collection.vsdc as vsdc
    requests=[]
    class FakeSession:
        def __init__(self,*a): pass
        def request(self,url,payload=None):
            requests.append((url,payload))
            if '/search?' in url:
                return b'<a href="/vi/s-detail/777">SYN: Ordinary shares</a>',url
            raw=b'''<h3 class="title-category">SYN - Ordinary shares</h3><div id="divlistArticlesTCPH_TCDK">
            <ul><li><a href="/ad/999">SYN: Test</a><div class="time-news">01/06/2026</div></li></ul>
            <button onclick="changePage_TCDK(2)"></button></div>'''
            return raw,url
        def close(self):pass
    monkeypatch.setattr(vsdc,'Session',FakeSession)
    registry={'vsdc':{'base_url':'https://vsdc.vn','search_path':'/vi/search','issuer_news_path':'/isuisser-tcdk/search','hosts':['vsdc.vn'],'max_pages':10}}
    with pytest.raises(VSDCError,match='lặp trang'): vsdc.collect('SYN',2024,2025,registry,tmp_path,as_of='2026-10-17')
    assert requests[-1][1]=={'SearchKey':'777','CurrentPage':2,'RecordOnPage':10}
    assert not any('/ad/999' in url for url,_ in requests)
    assert not (tmp_path/'data/processed').exists()


def test_collection_limit_and_missing_ticker_fail_without_network():
    from backend.collection.vsdc import collect
    for ticker,start,end in [('SYN',2025,2024),('https://wrong',2024,2025)]:
        with pytest.raises(ValueError): collect(ticker,start,end,{},Path('/tmp'))


def test_parser_credit_notice_is_evidence_not_second_share_issue():
    n=parse_notice(html('Thông báo ngày hạch toán của cổ phiếu thay đổi đăng ký niêm yết',
                        'Ngày giao dịch chính thức: 30/06/2026'),'SYN')
    assert n['kind']=='share_credit'
    assert n['trading_date']=='2026-06-30'
    assert n['share_ratio'] is None


def test_requirement_explains_missing_collection_without_inventing_year_results():
    from backend.dividends import dividend_requirements
    output = dividend_requirements(analyze_history(None, [2025], 'approved'), [2025])
    assert all(item['status'] == 'unavailable' for item in output)
    assert all(item['blockers'] == [{'year': None, 'reason': 'missing_dividend_event_ledger'}] for item in output if item['function'] != 'F05.3')
    assert next(item for item in output if item['function'] == 'F05.3')['blockers'] == [{'year': 2025, 'reason': 'missing_report'}]


def test_requirements_preserve_partial_years_and_exact_blocker():
    from backend.dividends import dividend_requirements
    history = analyze_history(ledger(approved=True), [2024, 2025], 'approved')
    items = {item['function']: item for item in dividend_requirements(history, [2024, 2025])}
    assert items['F05.1']['status'] == 'partial'
    assert items['F05.1']['available_years'] == [2025]
    assert items['F05.1']['blockers'] == [{'year': 2024, 'reason': 'no_cash_notice_not_zero'}]
    assert items['F05.5']['blockers'][1] == {'year': 2025, 'reason': 'missing_basic_eps'}


def test_requirement_distinguishes_unreviewed_from_missing_source():
    from backend.dividends import dividend_requirements
    history = analyze_history(ledger(), [2025], 'approved')
    first = dividend_requirements(history, [2025])[0]
    assert first['status'] == 'unavailable'
    assert first['blockers'] == [{'year': 2025, 'reason': 'dividend_source_not_approved'}]
    assert first['available_years'] == []


def test_timeline_reports_observed_dates_and_unsupported_sources_separately():
    from backend.dividends import dividend_requirements
    n = notice()
    n['scheduled_payment_date'] = '2026-07-15'
    history = analyze_history(ledger([n], approved=True), [2025], 'approved')
    timeline = dividend_requirements(history, [2025])[1]
    assert timeline['status'] == 'partial'
    assert timeline['blockers'] == []
    assert {c['status'] for c in timeline['source_checks']} == {'unknown'}
    assert timeline['facts'][0].startswith('Đã thu 1 thông báo')


def test_timeline_does_not_count_cash_from_unselected_year_or_canceled_notice():
    from backend.dividends import dividend_requirements
    entry = ledger([notice('1'), notice('2', year=2024)], approved=True)
    # Test the requirements contract independently of amendment validation/storage.
    history = analyze_history(entry, [2025], 'approved')
    next(n for n in history['timeline'] if n['notice_id'] == '1')['effective_status'] = 'canceled'
    timeline = dividend_requirements(history, [2025])[1]
    assert timeline['status'] == 'unavailable'
    assert timeline['facts'][0].startswith('Đã thu 0 thông báo')
    assert 'no_cash_notice_not_zero' in {b['reason'] for b in timeline['blockers']}


def test_timeline_missing_date_is_not_hidden_behind_generic_validation():
    from backend.dividends import dividend_requirements
    history = analyze_history(ledger([notice(record=None)]), [2025], 'preview')
    timeline = dividend_requirements(history, [2025])[1]
    assert {'missing_record_date', 'missing_payment_schedule', 'dividend_source_not_approved'} <= {
        b['reason'] for b in timeline['blockers']}


@pytest.mark.parametrize('supported,expected', [(False, 'unsupported'), (True, 'missing'), (None, 'unknown')])
def test_source_coverage_distinguishes_capability_from_missing_value(supported, expected):
    from backend.dividends import dividend_requirements
    history = analyze_history(ledger(approved=True), [2025], 'approved')
    history['source_capabilities'] = {'schema_version': 1, 'fields': {'ex_date': supported, 'policy_document': supported}}
    item = dividend_requirements(history, [2025])[1]
    assert {c['status'] for c in item['source_checks']} == {expected}
    actual_missing = {b['reason'] for b in item['blockers']}
    assert ('missing_ex_dividend_source' in actual_missing) is (supported is True)
    assert 'missing_annual_policy_source' not in actual_missing
    assert next(c for c in item['source_checks'] if c['field'] == 'policy_document')['required'] is False


def test_present_ex_date_requires_valid_date_and_reference_in_collected_sources():
    from backend.dividends import timeline_source_checks
    n = notice()
    n['ex_date'] = '2026-06-19'
    history = {'source_capabilities': {'schema_version': 1, 'fields': {'ex_date': True}}}
    assert timeline_source_checks(history, [n])[0]['status'] == 'missing'
    history['source_references'] = [n['source']]
    assert timeline_source_checks(history, [n])[0]['status'] == 'available'
    n['ex_date'] = '2026-02-30'
    assert timeline_source_checks(history, [n])[0]['status'] == 'missing'


def test_policy_reference_requires_stored_document_and_matching_profit_year():
    from backend.dividends import timeline_source_checks
    n = notice()
    policy = {'url': 'https://example.invalid/policy', 'sha256': 'b'*64, 'profit_years': [2024]}
    n['policy_document'] = policy
    history = {'source_capabilities': {'schema_version': 1, 'fields': {'policy_document': True}},
               'source_references': [n['source'], policy]}
    assert timeline_source_checks(history, [n])[1]['status'] == 'missing'
    policy['profit_years'] = [2025]
    assert timeline_source_checks(history, [n])[1]['status'] == 'available'
    history['source_references'] = [n['source']]
    assert timeline_source_checks(history, [n])[1]['status'] == 'missing'


def test_eps_review_blocker_is_identified_by_backend_not_ui():
    from backend.dividends import dividend_requirements
    entry = ledger(approved=True)
    entry['review']['resolution']['eps_basis_dates'] = {'2025': entry['payload']['as_of']}
    history = analyze_history(entry, [2025], 'approved', {2025: {'value': None, 'reason': 'not_approved'}})
    payout = dividend_requirements(history, [2025])[3]
    assert payout['blockers'] == [{'year': 2025, 'reason': 'eps_not_approved'}]


def test_parser_capabilities_are_saved_contract_not_assumed_for_old_collection():
    from backend.extraction.dividends import SOURCE_CAPABILITIES
    old = analyze_history(ledger(), [2025], 'preview')
    assert old['source_capabilities'] is None
    new = ledger()
    new['payload']['source_capabilities'] = deepcopy(SOURCE_CAPABILITIES)
    new['payload']['provenance'] = [new['payload']['notices'][0]['source']]
    history = analyze_history(new, [2025], 'preview')
    assert history['source_capabilities'] == SOURCE_CAPABILITIES
    assert history['source_references'] == [new['payload']['notices'][0]['source']]
    assert new['payload']['source_capabilities'] is not SOURCE_CAPABILITIES


def test_delete_saved_analysis_validates_snapshot_and_preserves_sources_and_other_saves(pg,tmp_path):
    from backend.storage.dividends import save_analysis
    payload, source = source_payload(tmp_path)
    collection_id = store_collection(payload,tmp_path,pg)
    review_collection(pg,collection_id,0,'approved','Tester','Synthetic review',{})
    with pg() as db:
        before = read_collection(db,'SYN')
    analysis = {'kind':'dividend','ticker':'SYN','snapshot_id':'a'*64}
    first = save_analysis(pg,analysis,'Delete only this synthetic note','test-operator')['id']
    second = save_analysis(pg,analysis,'Keep this note','test-operator')['id']
    class Reader:
        sessions=pg
        workspace=tmp_path
    with TestClient(create_app(None,Reader())) as client:
        route=f'/api/dividend-analyses/{first}'
        assert client.request('DELETE',route,json={'expected_snapshot':'invalid'}).status_code==422
        assert client.request('DELETE',route,json={'expected_snapshot':'b'*64}).status_code==409
        assert client.get(route).status_code==200
        deleted=client.request('DELETE',route,json={'expected_snapshot':'a'*64})
        assert deleted.status_code==200 and deleted.json()=={'deleted_id':first}
        assert client.get(route).status_code==404
        assert client.get(route+'?download=true').status_code==404
        assert client.request('DELETE',route,json={'expected_snapshot':'a'*64}).status_code==404
        assert client.get(f'/api/dividend-analyses/{second}').json()['user_note']=='Keep this note'
        assert [e['id'] for e in client.get('/api/dividend-analyses?ticker=SYN').json()['analyses']]==[second]
    with pg() as db:
        assert read_collection(db,'SYN')==before
    assert source.is_file()


def test_document_catalog_keeps_dividend_only_issuer_versions_and_exact_review_target(pg, tmp_path):
    payload, _ = source_payload(tmp_path)
    first = store_collection(payload, tmp_path, pg)
    review_collection(pg, first, 0, 'approved', 'Tester', 'Synthetic approval', {})
    newer = deepcopy(payload)
    newer['as_of'] = '2026-10-18'
    second = store_collection(newer, tmp_path, pg)
    class Reader:
        sessions = pg
        workspace = tmp_path
    with TestClient(create_app(None, Reader())) as client:
        # Reader không có danh mục BCTC: tài liệu cổ tức vẫn phải hiện đầy đủ.
        entries = client.get('/api/dividend-collections').json()['collections']
        assert [e['id'] for e in entries] == [second, first]
        assert [e['review_status'] for e in entries] == ['pending_review', 'approved']
        assert all(e['ticker'] == 'SYN' and e['notice_count'] == 1 for e in entries)
        old = client.get(f'/api/dividend-collections/{first}').json()['ledger']
        current = client.get(f'/api/dividend-collections/{second}').json()['ledger']
        assert old['id'] == first and old['review']['decision'] == 'approved'
        assert current['id'] == second and current['review'] is None
        assert client.get('/api/dividends/SYN').json()['ledger']['id'] == second
        assert client.get('/api/dividend-collections/999999').status_code == 404
        assert client.get('/api/dividend-collections/0').status_code == 422
