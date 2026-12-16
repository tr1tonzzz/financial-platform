"""Bằng chứng tổng năm tự trích và quyết định duyệt là hai bước riêng."""
import hashlib

import pymupdf
import pytest

from backend.collection.disclosure_evidence import inspect_disclosures, recognize_disclosure, retained_ocr_pages
from backend.dividends.history import analyze_history
from backend.extraction.dividend_policy import annual_policy_facts, document_policy_candidates
from backend.storage.dividends import read_collection, review_collection, store_collection
from test_dividend_history import pg, source_payload


@pytest.mark.parametrize('text,year,value', [
    ('Tổng mức cổ tức chi trả bằng tiền năm 2025 là 24% mệnh giá, tương đương 2.400\nđồng/cổ phần.', 2025, '2400'),
    ('Tổng cổ tức tiền mặt năm tài chính 2024: 1800 đồng/cổ phiếu.', 2024, '1800'),
    ('The total dividend paid in cash in 2025 is 24% of the par value, equivalent to 2,400\nVND/share.', 2025, '2400'),
    ('Tổng mức cổ tức chi trả bảng tiền năm 2025 là 24%, tương ứng 2.400 đồng/cổ phần.', 2025, '2400'),
])
def test_explicit_total_has_its_own_year_and_per_share_amount(text, year, value):
    fact, = annual_policy_facts(text)
    assert fact['profit_year'] == year and fact['total_dps_vnd'] == value
    assert fact['decision'] == 'cash_dividend_total'


@pytest.mark.parametrize('text', [
    'Tổng mức cổ tức còn lại bằng tiền năm 2025: 2.400 đồng/cổ phiếu.',
    'Tổng cổ tức tạm ứng đợt 1 bằng tiền năm 2025: 2.400 đồng/cổ phiếu.',
    'Tổng cổ tức bằng tiền năm 2025 dự kiến 2.400 đồng/cổ phiếu.',
    'Kế hoạch cổ tức: Tổng cổ tức bằng tiền năm 2025: 2.400 đồng/cổ phiếu.',
    'The total cash dividend in 2025 is at least 2,400 VND/share.',
    'Tổng cổ tức bằng tiền năm 2025 bằng 50% lợi nhuận sau thuế.',
    'Tổng cổ tức bằng tiền là 2.400 đồng/cổ phiếu.',
    'Tổng cổ tức bằng tiền năm 2 025: 2.400 đồng/cổ phiếu.',
    'Tổng cổ tức bằng tiền năm 2024 và năm 2025: 2.400 đồng/cổ phiếu.',
    'Tổng cổ tức bằng tiền năm 2025: 2.40 đồng/cổ phiếu.',
    'Tổng cổ tức bằng tiền năm 2025: 2.400,000 đồng/cổ phiếu.',
    'Tổng cổ tức bằng tiền năm 2025 chưa xác định. EPS năm 2025 là 2.400 đồng/cổ phiếu.',
    'Không thấy thông báo tiền mặt năm 2025.',
    'Cổ tức năm 2025 bằng cổ phiếu: 20%.',
])
def test_unclear_installment_plan_or_missing_notice_is_not_annual_proof(text):
    assert annual_policy_facts(text) == []


def document_payload(tmp_path, *, total='1000', blank=False):
    payload, _ = source_payload(tmp_path)
    document = pymupdf.open()
    page = document.new_page()
    if not blank:
        page.insert_textbox(pymupdf.Rect(30, 30, 550, 800),
            'RESOLUTION OF SHAREHOLDERS\nSynthetic Company\n'
            f'The total dividend paid in cash in 2025 is {total} VND/share.\n'
            'The approved total concerns the fiscal year and is independent of the individual payment dates.\n'
            'The board is authorized to organize payments according to the official timetable and published notices.')
    raw = document.tobytes()
    document.close()
    sha = hashlib.sha256(raw).hexdigest()
    path = tmp_path/'data/raw/ssc/disclosures'/f'{sha}.pdf'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    ref = {'path': str(path.relative_to(tmp_path)), 'sha256': sha, 'url': 'https://example.invalid/policy', 'filename': 'resolution.pdf'}
    payload['provenance'].append(ref)
    payload['supplementary_disclosures'] = {'documents': [{
        'document_id': 'ssc-synthetic', 'ticker': 'SYN', 'title': 'Resolution 2026',
        'report_type': 'Resolution', 'published_date': '2026-06-01',
        'source': payload['notices'][0]['source'], 'attachments': [ref]}]}
    return payload, ref


def test_pdf_reader_keeps_actual_page_hash_and_does_not_approve(pg, tmp_path):
    payload, ref = document_payload(tmp_path)
    inspect_disclosures(payload, tmp_path)
    fact, = document_policy_candidates(payload)
    assert fact['total_dps_vnd'] == '1000' and fact['page'] == 1
    assert fact['method'] == 'pdf_text' and fact['source']['sha256'] == ref['sha256']
    identifier = store_collection(payload, tmp_path, pg)
    with pg() as db:
        saved = read_collection(db, 'SYN', identifier)
    assert saved['review'] is None
    assert saved['document_policy_candidates'][0]['evidence_id'] == fact['evidence_id']
    assert analyze_history(saved, [2025], 'preview')['years'][0]['coverage_confirmed'] is False
    decision = review_collection(pg, identifier, 0, 'approved', 'Synthetic reviewer', 'Read the synthetic PDF',
        {'annual_cash_policies': {'2025': {'decision': fact['decision'], 'evidence_id': fact['evidence_id']}}}, review_scope='all')
    assert decision['resolution']['complete_years'] == [2025]
    with pg() as db:
        row = analyze_history(read_collection(db, 'SYN', identifier), [2025], 'approved')['years'][0]
    assert row['annual_dps']['value'] == '1000'
    assert row['reference_dps']['value'] == '1000'
    assert row['reference_dps']['basis_method'] == 'same_entitlement_basis'
    assert row['payout_percent']['value'] is None
    assert row['annual_confirmation']['page'] == 1


@pytest.mark.parametrize('defect', ['unknown_id', 'wrong_year', 'changed_total', 'changed_source', 'future_document', 'proposal'])
def test_invalid_or_out_of_scope_extracted_proof_cannot_be_approved(pg, tmp_path, defect):
    payload, _ = document_payload(tmp_path)
    inspect_disclosures(payload, tmp_path)
    fact = payload['disclosure_evidence']['annual_cash_policies'][0]
    proof = {'decision': fact['decision'], 'evidence_id': fact['evidence_id']}
    year = '2025'
    if defect == 'unknown_id': proof['evidence_id'] = 'f'*64
    if defect == 'wrong_year': year = '2024'
    if defect == 'changed_total': fact['total_dps_vnd'] = '9999'
    if defect == 'changed_source': fact['attachment_sha256'] = 'f'*64
    if defect == 'future_document': payload['supplementary_disclosures']['documents'][0]['published_date'] = '2099-01-01'
    if defect == 'proposal': payload['supplementary_disclosures']['documents'][0]['title'] = 'Draft proposal resolution'
    identifier = store_collection(payload, tmp_path, pg)
    with pytest.raises(ValueError):
        review_collection(pg, identifier, 0, 'approved', 'Tester', 'Synthetic',
                          {'annual_cash_policies': {year: proof}}, review_scope='all')
    with pg() as db:
        assert read_collection(db, 'SYN', identifier)['review'] is None


def test_scan_coverage_is_explicit_and_never_becomes_zero(tmp_path):
    payload, ref = document_payload(tmp_path, blank=True)
    inspect_disclosures(payload, tmp_path)
    assert document_policy_candidates(payload) == []
    record, = payload['disclosure_evidence']['documents']
    assert record['status'] == 'partial' and record['pages_needing_ocr'] == [1]
    with pytest.raises(ValueError, match='hash'):
        (tmp_path/ref['path']).write_bytes(b'%PDF altered')
        inspect_disclosures(payload, tmp_path)


def test_two_conflicting_totals_remain_distinct_candidates(tmp_path):
    payload, ref = document_payload(tmp_path, blank=True)
    text = 'Tổng cổ tức bằng tiền năm 2025: 1.000 đồng/cổ phiếu.\nTổng cổ tức bằng tiền năm 2025: 1.200 đồng/cổ phiếu.'
    inspect_disclosures(payload, tmp_path, {(ref['sha256'], 1): {'text': text, 'provenance': {'synthetic': True}}})
    assert {c['total_dps_vnd'] for c in document_policy_candidates(payload)} == {'1000', '1200'}


def test_source_total_disagreement_does_not_get_overwritten_to_match_installments(pg, tmp_path):
    payload, _ = document_payload(tmp_path, total='1200')
    inspect_disclosures(payload, tmp_path)
    fact, = document_policy_candidates(payload)
    identifier = store_collection(payload, tmp_path, pg)
    review_collection(pg, identifier, 0, 'approved', 'Tester', 'Synthetic discrepancy preserved',
        {'annual_cash_policies': {'2025': {'decision': fact['decision'], 'evidence_id': fact['evidence_id']}}}, review_scope='all')
    with pg() as db:
        row = analyze_history(read_collection(db, 'SYN', identifier), [2025], 'approved')['years'][0]
    assert row['known_dps']['value'] == '1000'
    assert row['annual_coverage']['status'] == 'conflicting'
    assert row['annual_confirmation']['total_dps_vnd'] == '1200'


def test_explicit_no_cash_clause_is_distinct_from_not_finding_cash():
    fact, = annual_policy_facts('Nghị quyết: Không chia cổ tức bằng tiền năm 2025.')
    assert fact['decision'] == 'no_cash_dividend' and fact['total_dps_vnd'] == '0'
    assert annual_policy_facts('Dự kiến không chia cổ tức bằng tiền năm 2025.') == []


def test_entire_annual_stock_distribution_is_explicit_zero_cash_but_an_installment_is_not():
    text = 'Thông qua phương án chi trả cổ tức năm 2024: Tỷ lệ chi trả: 20%. Hình thức chi trả: Toàn bộ bằng cổ phiếu.'
    fact, = annual_policy_facts(text)
    assert fact['profit_year'] == 2024 and fact['decision'] == 'no_cash_dividend'
    assert fact['zero_cash_reason'] == 'entire_annual_dividend_in_shares'
    assert annual_policy_facts(text.replace('Toàn bộ bằng', 'Bằng')) == []
    assert annual_policy_facts(text.replace('cổ tức năm', 'cổ tức đợt 1 năm')) == []
    assert annual_policy_facts('Đề xuất: '+text) == []


@pytest.mark.parametrize('rate', ['Tỷ lệ chi trả cổ tức bằng tiền mặt: 12%/Vốn điều lệ',
                                  '12%/Vốn điều lệ - Tỷ lệ chi trả cổ tức bằng tiền mặt'])
def test_annual_cash_percentage_requires_its_own_par_value_and_cash_section(rate):
    text = f'Phương án chi trả cổ tức năm 2025 bằng tiền mặt Mệnh giá: 20.000 VND/cổ phần {rate}'
    fact, = annual_policy_facts(text)
    assert fact['total_dps_vnd'] == '2400'
    assert fact['calculation']['inputs'] == {'cash_percent': '12', 'par_value_vnd': '20000'}
    assert annual_policy_facts(text.replace('Mệnh giá: 20.000 VND/cổ phần', '')) == []
    assert annual_policy_facts(text.replace('12%/Vốn điều lệ', '12% lợi nhuận sau thuế')) == []
    assert annual_policy_facts(text.replace('2025 bằng tiền', '2025 bằng cổ phiếu')) == []
    assert annual_policy_facts(text+' Tỷ lệ khác: 20%/Vốn điều lệ') == []
    assert annual_policy_facts('Dự kiến: '+text) == []


def test_reviewed_entire_stock_policy_proves_zero_for_its_year_only(pg, tmp_path):
    payload, ref = document_payload(tmp_path, blank=True)
    text = 'Thông qua phương án chi trả cổ tức năm 2024: Tỷ lệ chi trả: 20%. Hình thức chi trả: Toàn bộ bằng cổ phiếu.'
    inspect_disclosures(payload, tmp_path, {(ref['sha256'], 1): {'text': text, 'provenance': {'synthetic': True}}})
    fact, = document_policy_candidates(payload)
    identifier = store_collection(payload, tmp_path, pg)
    review_collection(pg, identifier, 0, 'approved', 'Tester', 'Read synthetic closed distribution policy',
        {'annual_cash_policies': {'2024': {'decision': fact['decision'], 'evidence_id': fact['evidence_id']}}}, review_scope='all')
    with pg() as db:
        rows = analyze_history(read_collection(db, 'SYN', identifier), [2024, 2025], 'approved')['years']
    assert rows[0]['known_dps']['value'] == rows[0]['reference_dps']['value'] == '0'
    assert rows[0]['coverage_confirmed'] is True
    assert rows[1]['known_dps']['value'] == '1000' and rows[1]['coverage_confirmed'] is False
    from backend.dividends import dividend_requirements
    with pg() as db:
        history = analyze_history(read_collection(db, 'SYN', identifier), [2024], 'approved')
    requirement = next(r for r in dividend_requirements(history, [2024]) if r['function'] == 'F05.2')
    assert requirement['status'] == 'available' and requirement['blockers'] == []
    assert next(c for c in requirement['source_checks'] if c['field'] == 'ex_date')['status'] == 'not_applicable'


def test_zero_cash_needs_no_share_factor_but_retains_material_eps_checks():
    from backend.dividends.basis import payout_basis
    from test_dividend_history import ledger
    source = ledger(approved=True)
    source['review']['resolution']['basis_complete'] = False
    eps = {'value': '1800', 'source_kind': 'pdf_statement', 'run_id': 1,
           'evidence': {'ticker': 'SYN', 'scope': 'consolidated', 'fiscal_year': 2024,
                        'report_published_date': '2025-03-01', 'source_sha256': 'a'*64},
           'comparative_check': {'status': 'different'},
           'version_context': {'status': 'restatement_disclosed'}}
    zero = {'decision': 'no_cash_dividend'}
    check = payout_basis(source, 2024, eps, [], [], zero)
    assert check['status'] == 'verified' and check['zero_is_basis_invariant'] is True
    assert check['preserved_eps_basis_context'] == ['eps_restatement_requires_basis']
    eps['reconciliation'] = {'status': 'different'}
    assert payout_basis(source, 2024, eps, [], [], zero)['reason'] == 'conflicting_calculated_eps'


def test_an_empty_year_does_not_inherit_approved_label_from_another_year(pg, tmp_path):
    payload, _ = source_payload(tmp_path)
    identifier = store_collection(payload, tmp_path, pg)
    review_collection(pg, identifier, 0, 'approved', 'Tester', 'Only the observed cash notice', {}, review_scope='all')
    with pg() as db:
        row = analyze_history(read_collection(db, 'SYN', identifier), [2024], 'approved')['years'][0]
    assert row['source_review_status'] == 'no_cash_source'
    assert row['known_dps']['value'] is None and row['known_dps']['reason'] == 'no_cash_notice_not_zero'


def test_policy_source_check_only_requires_years_selected_in_analysis():
    from backend.dividends import timeline_source_checks
    source = {'url': 'https://example.invalid/notice', 'sha256': 'a'*64}
    policy_source = {'url': 'https://example.invalid/policy', 'sha256': 'b'*64}
    history = {'years': [{'year': 2025, 'annual_confirmation': {'source': policy_source}}],
               'source_references': [source, policy_source]}
    notice = {'notice_id': 'multi', 'source': source,
              'components': [{'profit_year': 2024}, {'profit_year': 2025}]}
    check = next(c for c in timeline_source_checks(history, [notice]) if c['field'] == 'policy_document')
    assert check['status'] == 'available' and check['missing_notice_ids'] == []


def test_ocr_page_request_is_validated_before_running_models(tmp_path):
    from types import SimpleNamespace
    payload, ref = document_payload(tmp_path)
    settings = SimpleNamespace(workspace=tmp_path)
    for pages in ['0', '2', '2-1', 'one', '1,']:
        with pytest.raises(ValueError, match='trang|Trang'):
            recognize_disclosure(payload, settings, tmp_path/'profile.json', 'ssc-synthetic', ref['sha256'], pages)


def test_replaced_ocr_page_does_not_require_reusing_stale_files(tmp_path):
    from types import SimpleNamespace
    payload = {'disclosure_evidence': {'ocr_observations': [
        {'attachment_sha256': 'a'*64, 'page': 1, 'provenance': {'ocr_page_path': '../outside.json', 'ocr_page_sha256': 'b'*64}}]}}
    settings = SimpleNamespace(workspace=tmp_path)
    assert retained_ocr_pages(payload, settings, replaced={('a'*64, 1)}) == {}
    with pytest.raises(ValueError, match='hash'):
        retained_ocr_pages(payload, settings)


def test_recognition_split_does_not_break_a_number_at_a_narrow_glyph_gap():
    from PIL import Image, ImageDraw
    from backend.ocr.recognition import predict_line
    image = Image.new('L', (600, 40), 0)
    draw = ImageDraw.Draw(image)
    # Một khoảng từ thật ở x=300, hai khe giữa chữ số gần giới hạn crop.
    draw.rectangle((296, 0, 307, 39), fill=255)
    draw.rectangle((380, 0, 381, 39), fill=255)
    draw.rectangle((395, 0, 396, 39), fill=255)
    class Predictor:
        def predict(self, crop, return_prob):
            return 'synthetic', .9
    _, _, segments = predict_line(Predictor(), image)
    assert segments[0]['right'] == 302
    assert segments[-1]['right'] == 600
