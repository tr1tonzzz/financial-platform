"""Giữ dữ liệu duyệt, snapshot và nguồn cha trước khi dọn các lượt chạy dư."""
from backend.storage.maintenance import retained_ids, references


def run(identifier, version=1, pipeline='ssc_html_statements_v1', reviewed=False):
    return dict(id=identifier, version_id=version, pipeline=pipeline, reviewed=reviewed)


def collection(identifier, ticker='SYN', start=2023, end=2025, reviewed=False, parent=None):
    return dict(id=identifier, ticker=ticker, start_year=start, end_year=end,
                as_of='2026-10-21', reviewed=reviewed, parent_id=parent)


def test_reviewed_and_latest_runs_are_kept_without_discarding_independent_sources():
    rows=[run(1,reviewed=True),run(2),run(3),run(4,version=2)]
    assert retained_ids(rows,[],[])[0] == {1,3,4}


def test_full_pdf_replaces_only_unreviewed_six_metric_run_for_the_same_source():
    rows=[run(1,pipeline='manual_pdf_paddle_detection_vietocr_v1'),
          run(2,pipeline='pdf_financial_statements_v1'),
          run(3,version=2,pipeline='manual_pdf_paddle_detection_vietocr_v1')]
    assert retained_ids(rows,[],[])[0] == {2,3}


def test_saved_analysis_protects_all_nested_input_versions_and_collection():
    payload={'history':{'collection':{'id':1},'years':[{'basic_eps':{'run_id':1,'comparative_run_id':2}}]},
             'financial_source_plan':[{'primary_run_id':3,'supplement_run_id':4}], 'run_ids':[5]}
    assert references(payload) == ({1,2,3,4,5},{1})
    assert retained_ids([run(i) for i in range(1,7)],[collection(1),collection(2)],[payload]) == ({1,2,3,4,5,6},{1,2})


def test_reviewed_ledger_retains_full_parent_chain_but_not_unrelated_iterations():
    rows=[collection(1),collection(2,parent=1),collection(3),collection(4,parent=2,reviewed=True)]
    assert retained_ids([],rows,[])[1] == {1,2,4}


def test_different_issuer_range_or_cutoff_is_not_treated_as_an_obsolete_duplicate():
    older=collection(1,start=2020);newer=collection(2,start=2024);other=collection(3,ticker='OTHER')
    assert retained_ids([],[older,newer,other],[])[1] == {1,2,3}
    newer.update(start_year=2020,as_of='2026-10-01')
    assert retained_ids([],[older,newer,other],[])[1] == {1,2,3}


def test_file_plan_keeps_referenced_raw_and_ocr_but_retires_unreferenced_copies(tmp_path):
    from types import SimpleNamespace as Row
    from backend.storage.maintenance import make_plan
    root = tmp_path
    raw=root/'data/raw/ssc/attachments';raw.mkdir(parents=True)
    (raw/'keep.pdf').write_bytes(b'kept source')
    (raw/'extra.pdf').write_bytes(b'retired source')
    good=root/'runtime/processing/good';good.mkdir(parents=True)
    (good/'crop.png').write_bytes(b'kept crop')
    bad=root/'runtime/processing/bad';bad.mkdir()
    (bad/'crop.png').write_bytes(b'retired crop')
    names=['documents','document_versions','extraction_runs','candidates','candidate_reviews','financial_statements',
           'statement_lines','report_reviews','dividend_collections','dividend_reviews','dividend_analyses',
           'saved_analyses']
    state={name:[] for name in names}
    state['document_versions']=[Row(id=1,path='data/raw/ssc/attachments/keep.pdf',source={},sha256='a'*64)]
    state['extraction_runs']=[Row(id=1,document_version_id=1,pipeline='ssc_html_statements_v1',provenance={})]
    state['candidates']=[Row(id=1,extraction_run_id=1,evidence={'crop_path':'runtime/processing/good/crop.png'})]
    plan=make_plan(state,root)
    paths={f['path'] for f in plan['files']}
    assert paths == {'data/raw/ssc/attachments/extra.pdf','runtime/processing/bad'}
    assert (raw/'keep.pdf').exists() and (good/'crop.png').exists() # xem trước không xóa tệp


def test_saved_note_keeps_superseded_run_it_was_computed_from(tmp_path):
    from types import SimpleNamespace as Row
    from backend.storage.maintenance import make_plan
    names=['documents','document_versions','extraction_runs','candidates','candidate_reviews','financial_statements',
           'statement_lines','report_reviews','dividend_collections','dividend_reviews','dividend_analyses',
           'saved_analyses']
    state={name:[] for name in names}
    # Cùng nguồn/pipeline: bản 2 mới hơn thay bản 1, trừ khi một nhận định đã lưu dùng bản 1.
    state['extraction_runs']=[Row(id=i,document_version_id=1,pipeline='ssc_html_statements_v1',provenance={})
                              for i in (1,2)]
    assert make_plan(state,tmp_path)['remove_runs']==[1]
    state['saved_analyses']=[Row(id=9,payload={'series':[{'points':[{'run_id':1}]}]})]
    plan=make_plan(state,tmp_path)
    assert plan['remove_runs']==[] and plan['saved_note_ids']==[9]
