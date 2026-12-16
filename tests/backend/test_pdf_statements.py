"""Bố cục tổng hợp, không chứa bộ số tham chiếu của doanh nghiệp thật."""
from copy import deepcopy

import pytest

from backend.dividends import basic_eps, outflow, analyze_dividends
from backend.extraction.pdf_statements import parse_pdf_statements, pdf_number, pdf_statement_kind
from backend.api.service import ReportReader
from backend.storage.repository import persist, read_statements
from backend.storage.reviews import approve_report
from test_reviews import review_db


def entry(text, x, y, width=100):
    return {'text': text, 'bbox': [x,y,x+width,y+24], 'id': f'{x}:{y}',
            'confidence': .9, 'crop_sha256': 'a'*64}


def pdf_fixture(*, code_left=False, scale=1, reverse=False):
    year = 2025
    def table(index, title, rows, instant=False):
        entries = [entry(title, 50, 20, 700), entry('Đơn vị tính: VND', 600, 145, 200),
                   entry('Mã số', 50 if code_left else 550, 100, 60)]
        xs = [900,680] if reverse else [680,900]
        for role, x in zip(['current','comparative'],xs,strict=True):
            entries.append(entry(('Số cuối năm' if role=='current' else 'Số đầu năm') if instant else
                                  'Năm nay' if role=='current' else 'Năm trước', x, 100, 110))
        for i, (code,label,current,prior) in enumerate(rows):
            y=250+i*70
            entries += [entry(code, 50 if code_left else 550,y,50),
                        entry(label,130 if code_left else 50,y,400),
                        entry(current,xs[0],y,140),entry(prior,xs[1],y,140)]
        return {'pdf_page_index':index,'image_width':1100,'image_height':1500,'entries':entries}
    pages = [{'pdf_page_index':0,'image_width':1100,'image_height':1500,'entries':[
        entry('Công ty cổ phần tổng hợp',30,20,600),
        entry('Báo cáo kiểm toán độc lập cho năm tài chính kết thúc ngày 31 tháng 12 năm 2025',30,80,1000),
        entry('Năm tài chính bắt đầu ngày 01 tháng 01 và kết thúc ngày 31 tháng 12.',30,170,1000)]},
        table(1,'Bảng cân đối kế toán hợp nhất', [('110','Tiền và các khoản tương đương tiền','1000','500'),
             ('270','Tổng cộng tài sản','10000','8000'), ('300','Nợ phải trả','3000','2000'),
             ('400','Vốn chủ sở hữu','7000','6000')],True),
        table(2,'Báo cáo kết quả hoạt động kinh doanh hợp nhất',[
             ('50','Tổng lợi nhuận kế toán trước thuế','100','90'),('60','Lợi nhuận sau thuế','80','70'),
             ('61','Lợi nhuận sau thuế của công ty mẹ','75','65'),
             ('62','Lợi nhuận sau thuế của cổ đông không kiểm soát','5','5'),
             ('70','Lãi cơ bản trên cổ phiếu','7','6')]),
        table(3,'Báo cáo lưu chuyển tiền tệ hợp nhất',[
             ('01','Lợi nhuận trước thuế','100','90'),('20','Lưu chuyển tiền thuần từ hoạt động kinh doanh','200','180'),
             ('21','Tiền chi mua sắm, xây dựng TSCĐ và các tài sản dài hạn khác','(50)','(40)'),
             ('36','Cổ tức, lợi nhuận đã trả cho chủ sở hữu','(20)','(10)')])]
    pages.append({'pdf_page_index':4,'image_width':1100,'image_height':1500,'entries':[
        entry('Thuyết minh báo cáo tài chính hợp nhất',30,20,700),entry('LÃI CƠ BẢN TRÊN CỔ PHIẾU',30,80,500),
        entry('Năm nay',680,180,110),entry('Năm trước',900,180,110),
        entry('Lợi nhuận phân bổ cho cổ đông sở hữu cổ phiếu phổ thông (VND)',30,280,580),
        entry('700',680,280,140),entry('600',900,280,140),
        entry('Số cổ phiếu phổ thông bình quân gia quyền',30,400,580),
        entry('100',680,400,140),entry('100',900,400,140)]})
    for p in pages:
        p['image_width'] *= scale; p['image_height'] *= scale
        for e in p['entries']: e['bbox']=[v*scale for v in e['bbox']]
    source={'ticker':'SYN','fiscal_year':year,'scope':'consolidated','pdf_pages':len(pages),
            'expected_legal_name':'Công ty cổ phần tổng hợp','source_format':'pdf',
            'sha256':'e'*64,'path':'synthetic.pdf','acquisition_mode':'automatic_ssc_pdf'}
    return pages, source


def report_from(pages, source):
    rows, tables, summary = parse_pdf_statements(pages,source)
    return {'run_id':1,'ticker':source['ticker'],'fiscal_year':source['fiscal_year'],
            'scope':'consolidated','sha256':source['sha256'],'source':{**source,'context_status':'verified_pdf_statements'},
            'pipeline':'pdf_financial_statements_v1','processing':summary,'statements':tables,
            'dataset_approved':False,'dataset_review':None}, rows


@pytest.mark.parametrize('code_left',[False,True])
@pytest.mark.parametrize('scale',[.7,1,2.2])
@pytest.mark.parametrize('reverse',[False,True])
def test_pdf_financial_rows_and_eps_use_layout_not_issuer_or_page_constants(code_left,scale,reverse):
    pages,source=pdf_fixture(code_left=code_left,scale=scale,reverse=reverse)
    before=deepcopy(pages)
    report,rows=report_from(pages,source)
    assert report['processing']['primary_ready'] is True
    assert {r['metric_code']:r['value_vnd'] for r in rows} == {
        'net_income_total':'80','cfo':'200','cash_equivalents':'1000',
        'total_assets':'10000','total_liabilities':'3000','total_equity':'7000'}
    eps=basic_eps(report,'preview')
    assert eps['value']=='7' and eps['source_kind']=='pdf_statement'
    assert eps['calculation']['value']=='7' and eps['reconciliation']['status']=='matched'
    assert basic_eps(report,'approved')['value'] is None
    assert outflow(report,'capex','preview')['value']=='50'
    assert outflow(report,'distribution','preview')['value']=='20'
    assert pages==before


@pytest.mark.parametrize('raw,value',[('1.234','1234'),('1,234','1234'),('1.234 567','1234567'),
                                     ('(1 234.567)','-1234567'),('—',None),('',None),('1.23',None),
                                     ('1.234.567 2.345.678',None),('0','0')])


def test_pdf_number_preserves_missing_and_rejects_ambiguous_groups(raw,value):
    parsed=pdf_number(raw)
    assert (str(parsed) if parsed is not None else None)==value


def test_dense_basic_and_diluted_eps_rows_are_not_mixed():
    pages,source=pdf_fixture()
    eps=[e for e in pages[2]['entries'] if e['text']=='70'][0]
    y=eps['bbox'][1]+26
    pages[2]['entries'] += [entry('71',550,y,50),entry('Lãi suy giảm trên cổ phiếu',50,y,400),
                           entry('5',680,y,140),entry('4',900,y,140)]
    report,_=report_from(pages,source)
    assert basic_eps(report,'preview')['value']=='7'


def test_pdf_units_are_per_statement_and_not_multiplied_twice():
    pages,source=pdf_fixture()
    next(e for e in pages[1]['entries'] if 'Đơn vị' in e['text'])['text']='Đơn vị tính: nghìn đồng'
    report,rows=report_from(pages,source)
    assert next(r for r in rows if r['metric_code']=='total_assets')['value_vnd']=='10000000'
    assert basic_eps(report,'preview')['value']=='7'


def test_an_unlabelled_money_total_never_takes_the_share_label_from_the_next_row():
    pages,source=pdf_fixture()
    note=pages[-1]
    note['entries']=[e for e in note['entries'] if not e['text'].startswith('Lợi nhuận phân bổ')]
    for e in note['entries']:
        if e['text'].startswith('Số cổ phiếu'):e['bbox'][1:4:2]=[310,334]
        elif e['bbox'][1]==400:e['bbox'][1:4:2]=[340,364]
    report,_=report_from(pages,source)
    inputs=basic_eps(report,'preview')['financial_inputs']
    assert inputs['weighted_average_ordinary_shares']['value']=='100'
    assert inputs['eps_earnings']['value'] is None


@pytest.mark.parametrize('merge', [False, True])
def test_multiline_statement_label_keeps_values_below_its_code_without_taking_next_row(merge):
    pages, source = pdf_fixture()
    page = pages[3]
    values = [e for e in page['entries'] if e['bbox'][1] == 390 and e['text'] in {'(50)', '(40)'}]
    for e in values: e['bbox'][1] += 30; e['bbox'][3] += 30
    if merge:
        page['entries'] = [e for e in page['entries'] if e not in values]
        page['entries'].append(entry('(50) (40)', 680, 420, 360))
    report, _ = report_from(pages, source)
    assert outflow(report, 'capex', 'preview')['value'] == '50'
    assert outflow(report, 'distribution', 'preview')['value'] == '20'


def subtotal_fixture(value='700', ambiguous=False):
    pages, source = pdf_fixture()
    note = pages[-1]
    note['entries'] = [e for e in note['entries'] if e['bbox'][1] < 280]
    note['entries'] += [entry('Lợi nhuận thuần thuộc các cổ đông công ty mẹ (VND)',30,250,570),
                        entry('800',680,250,140),entry('700',900,250,140),
                        entry('Trích quỹ khen thưởng và phúc lợi (VND)',30,310,570),
                        entry('(100)',680,310,140),entry('(100)',900,310,140),
                        entry(value,680,370,140),entry('600',900,370,140),
                        entry('Số cổ phiếu phổ thông bình quân gia quyền',30,500,570),
                        entry('100',680,500,140),entry('100',900,500,140)]
    if ambiguous: note['entries'] += [entry('650',680,425,140),entry('550',900,425,140)]
    return pages, source


@pytest.mark.parametrize('value,expected,status', [('700','7','matched'), ('900','9','different')])
def test_unlabelled_eps_numerator_uses_unique_subtotal_layout_not_a_number_chosen_to_match_eps(value, expected, status):
    pages, source = subtotal_fixture(value)
    before = deepcopy(pages)
    report, _ = report_from(pages, source)
    eps = basic_eps(report, 'preview')
    assert eps['financial_inputs']['eps_earnings']['value'] == value
    assert eps['calculation']['value'] == expected and eps['reconciliation']['status'] == status
    assert pages == before and not report['dataset_approved']


def test_ambiguous_subtotals_cannot_supply_an_eps_numerator():
    report, _ = report_from(*subtotal_fixture(ambiguous=True))
    assert basic_eps(report, 'preview')['financial_inputs']['eps_earnings']['value'] is None


def test_restatement_header_is_evidence_of_version_context_not_a_replacement_eps():
    pages, source = pdf_fixture()
    pages[-1]['entries'].append(entry('(Trình bày lại)',900,211,150))
    report, _ = report_from(pages, source)
    published = basic_eps(report, 'preview')
    comparative = basic_eps(report, 'preview', year=2024)
    assert published['value'] == '7' and comparative['value'] == '6'
    assert comparative['evidence']['restatement_disclosures'][0]['fiscal_year'] == 2024


def analysis_report():
    report, rows = report_from(*pdf_fixture())
    report['company_name'] = 'Synthetic issuer'
    report['metrics'] = [{'id': i+1, 'metric_code': r['metric_code'], 'value': r['value_vnd'],
                          'approved_value': None, 'review_status': 'pending_review', 'review_revision': 0,
                          'unit': 'VND', 'evidence': r.get('evidence') or {}} for i,r in enumerate(rows)]
    return report


@pytest.mark.parametrize('mode', ['preview', 'approved'])
def test_cash_analysis_uses_actual_comparative_column_without_fabricating_prior_year_report(mode):
    report = analysis_report()
    before = deepcopy(report)
    output = analyze_dividends([report], mode=mode, requested_years=[2024,2025])
    prior = output['points'][0]
    assert prior['year'] == 2024 and prior['run_id'] == report['run_id']
    assert prior['source_fiscal_year'] == 2025 and prior['source_column_role'] == 'comparative'
    assert prior['inputs']['cfo']['value'] == ('180' if mode == 'preview' else None)
    assert prior['inputs']['capex']['value'] == ('40' if mode == 'preview' else None)
    assert prior['inputs']['distribution']['value'] == ('10' if mode == 'preview' else None)
    assert prior['calculations']['cash_after_distribution']['value'] == ('130' if mode == 'preview' else None)
    assert report == before


def test_a_selected_original_report_is_not_replaced_by_a_newer_comparative_cash_value():
    from test_dividends import report as cash_report
    newer = analysis_report()
    original = cash_report(year=2024,run=2,cfo='111',capex='')
    output = analyze_dividends([original,newer], mode='preview')['points'][0]
    assert output['run_id'] == 2 and output['inputs']['cfo']['value'] == '111'
    assert output['inputs']['capex']['value'] is None
    assert output['source_column_role'] == 'current'


@pytest.mark.parametrize('conflict',[False,True])
def test_repeated_note_facts_need_identical_values_and_keep_all_locations(conflict):
    pages,source=pdf_fixture();report,_=report_from(pages,source)
    note=deepcopy(report['statements'][-1]);note['key']='EPS-NOTE-6'
    if conflict:note['lines'][-1]['cells'][0]='200'
    report['statements'].append(note)
    shares=basic_eps(report,'preview')['financial_inputs']['weighted_average_ordinary_shares']
    assert shares['value']==(None if conflict else '100')
    if conflict:assert shares['reason']=='ambiguous_financial_row'
    else:assert len(shares['evidence']['corroborating_locations'])==2


def test_three_numeric_columns_in_notes_are_not_read_as_a_current_comparative_pair():
    pages,source=pdf_fixture();pages[-1]['entries'].append(entry('123',560,400,60))
    report,_=report_from(pages,source)
    assert basic_eps(report,'preview')['financial_inputs']['weighted_average_ordinary_shares']['value'] is None


def test_form_code_and_title_stem_can_classify_a_damaged_title_without_guessing_from_numbers():
    pages,_=pdf_fixture();page=pages[2]
    page['entries'][0]['text']='Báo cáo kết quả hoạt động bị hỏng chữ cuối tiêu đề'
    assert pdf_statement_kind(page) is None
    page['entries'].append(entry('Mẫu số B 02 - DN/HN',800,40,250))
    assert pdf_statement_kind(page)=='income_statement'
    page['entries'][0]['text']='Thuyết minh về kết quả hoạt động kinh doanh'
    assert pdf_statement_kind(page) is None


@pytest.mark.parametrize('label,available',[
    ('Lưu chuyển tiền thuần từ hoạth động kinh doanh',True),
    ('Lưu chuyển tiền thuần từ hoạt động đầu tư',False)])


def test_pdf_label_tolerance_never_changes_numbers_or_accepts_a_different_business_line(label,available):
    pages,source=pdf_fixture()
    row=next(e for e in pages[3]['entries'] if e['text']=='Lưu chuyển tiền thuần từ hoạt động kinh doanh')
    row['text']=label
    report,rows=report_from(pages,source)
    cfo=next(r for r in rows if r['metric_code']=='cfo')
    assert cfo['value_vnd']==('200' if available else None)
    if available:
        assert cfo['evidence']['label_match']=='approximate_requires_review'
        assert cfo['evidence']['row_label']==label


def test_an_annual_document_cover_never_turns_a_quarter_table_into_an_annual_table():
    pages,source=pdf_fixture()
    pages[2]['entries'][0]['text']='Báo cáo kết quả hoạt động kinh doanh hợp nhất cho quý 4'
    report,rows=report_from(pages,source)
    assert not report['processing']['primary_ready']
    assert next(r for r in rows if r['metric_code']=='net_income_total')['value_vnd'] is None


@pytest.mark.parametrize('problem',['issuer','year','unit','missing_page','duplicate_eps','unverified_ocr'])
def test_pdf_gaps_or_ambiguity_never_produce_a_successful_primary_report(problem):
    pages,source=pdf_fixture()
    if problem=='issuer':source['expected_legal_name']='Công ty khác'
    elif problem=='year':source['fiscal_year']=2024
    elif problem=='unit':next(e for e in pages[2]['entries'] if 'Đơn vị' in e['text'])['text']='Đơn vị tính: USD'
    elif problem=='missing_page':pages.pop()
    elif problem=='duplicate_eps':
        copy=deepcopy(pages[2]);copy['pdf_page_index']=5;pages.append(copy);source['pdf_pages']+=1
    report,_=report_from(pages,source)
    if problem=='unverified_ocr':
        report['processing']['all_pages_processed']=False
        assert basic_eps(report,'preview')['reason']=='unsupported_statement_source'
    else:
        assert not report['processing']['primary_ready']


def test_pdf_storage_review_and_readback_use_existing_workflow_without_auto_approval(review_db,tmp_path):
    pages,source=pdf_fixture();rows,tables,summary=parse_pdf_statements(pages,source)
    source['context_status']='verified_pdf_statements'
    sessions,_,_=review_db
    run,_=persist(source,rows,summary,sessions,statements=tables)
    reader=ReportReader(sessions,tmp_path)
    report=reader.report(run)
    assert report['pipeline']=='pdf_financial_statements_v1'
    assert not report['dataset_approved'] and report['dataset_reviews']==[]
    assert basic_eps(report,'preview')['value']=='7'
    revisions={str(m['id']):m['review_revision'] for m in report['metrics']}
    approve_report(sessions,run,'Synthetic reviewer','Synthetic PDF evidence checked',revisions)
    approved=reader.report(run)
    assert basic_eps(approved,'approved')['value']=='7'
    assert basic_eps(approved,'approved')['calculation']['value']=='7'
    assert read_statements(run,sessions)==sorted(tables,key=lambda t:t['key'])
