"""Chứng từ bổ sung không thay điều khoản chính sách đã được đọc/đối chiếu."""
import hashlib

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.api.service import ReportReader
from backend.collection.disclosures import relevant_disclosure, missing_policy_years, collect_disclosures, supplement_collection
from backend.collection.models import CollectionError
from backend.dividends.history import analyze_history
from backend.dividends import dividend_requirements
from backend.storage.dividends import store_collection, source_path
from test_dividend_history import pg, source_payload, html, ledger, notice
from backend.extraction.dividends import parse_notice


@pytest.mark.parametrize('kind,title,expected', [
    ('Nghị quyết ĐHĐCĐ', 'Nghị quyết và biên bản họp 2026', True),
    ('Báo cáo thường niên', 'Annual report 2025', True),
    ('Ngày đăng ký cuối cùng', 'Chi trả cổ tức còn lại 2024 và tạm ứng 2025', False),
    ('Nghị quyết hội đồng quản trị', 'Phân phối lợi nhuận', True),
    ('Thay đổi nhân sự', 'Từ nhiệm TV HĐQT', False),
    ('Nghị quyết hội đồng quản trị', 'Bổ nhiệm thư ký', False),
    ('Báo cáo tài chính hợp nhất', 'BCTC 2025', False),
    ('Báo cáo thường niên', 'Báo cáo ESG 2025', False),
    ('Nghị quyết hội đồng quản trị', 'Chi trả cổ tức đợt 1 năm 2025', False),
    ('Nghị quyết hội đồng quản trị', 'Tổng cổ tức tiền mặt cả năm 2025', True),
    ('Tài liệu ĐHĐCĐ', 'Tờ trình nghị quyết phân phối lợi nhuận', False),
    ('CBTT khác', 'Resolution of 2026 AGM', True),
])
def test_discovery_classifies_documents_without_assuming_profit_year(kind, title, expected):
    record = {'cells': ['1', 'HOSE', 'SYN', kind, 'Synthetic company', title, '01/06/2026', '']}
    assert relevant_disclosure(record, 2023, '2026-10-19') is expected
    record['cells'][6] = '01/06/2027'
    assert relevant_disclosure(record, 2023, '2026-10-19') is False
    record['cells'][6] = '???'
    with pytest.raises(CollectionError): relevant_disclosure(record, 2023, '2026-10-19')


def annual_notice(total='1000', dps='1000'):
    entry = notice(dps=dps)
    entry['source_text'] = f'Tổng cổ tức tiền mặt năm 2025: {int(total):,} đồng/cổ phiếu.'.replace(',', '.')
    return entry


def annual_payload(notices):
    payload = ledger(notices)['payload']
    payload['start_year'] = 2025
    return payload


def test_explicit_matching_vsdc_total_avoids_ssc_without_network_or_approval(tmp_path):
    payload = annual_payload([annual_notice()])
    # Registry không có SSC: khi đủ bằng chứng không được mở browser,
    # yêu cầu thêm nguồn hoặc tự thay trạng thái duyệt.
    assert missing_policy_years(payload) == []
    assert collect_disclosures('SYN', 2025, payload['as_of'], {}, tmp_path, payload=payload)['status'] == 'not_needed'
    assert not list(tmp_path.iterdir())
    assert 'review' not in payload and 'supplementary_disclosures' not in payload


def test_normal_collection_never_scans_ssc_even_when_annual_policy_is_missing(monkeypatch, tmp_path):
    from backend.collection import disclosures
    payload = annual_payload([notice()])
    payload['provenance'] = []
    monkeypatch.setattr(disclosures, 'collect_disclosures', lambda *a, **kw: pytest.fail('Không được mở danh mục SSC'))
    result = supplement_collection(payload, {}, tmp_path)
    assert result['status'] == 'not_requested' and result['documents'] == []
    assert result['selection']['remaining_years'] == [2025]
    assert payload['supplementary_disclosures']['status'] == 'not_requested'
    assert payload['notices'][0]['components'][0]['dps_vnd'] == '1000'
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('notices', [
    [], [notice()], [annual_notice(total='1200')],
    [annual_notice(), notice('duplicate')],
    [{**annual_notice(), 'reasons': ['cash_ratio_amount_mismatch']}],
    [annual_notice(), {**notice('different'), 'source_text': 'Tổng cổ tức tiền mặt năm 2025: 2.000 đồng/cổ phiếu.'}],
    [annual_notice(), {**notice('amendment'), 'kind': 'amendment', 'parse_status': 'unresolved',
                       'reasons': ['unresolved_amendment'], 'source_text': 'Hủy thông báo chi trả cổ tức'}],
])
def test_missing_conflicting_and_unresolved_sources_do_not_close_annual_gap(notices):
    assert missing_policy_years(annual_payload(notices)) == [2025]


def test_explicit_total_does_not_close_other_year_or_incomplete_catalog():
    payload = annual_payload([annual_notice()])
    payload['start_year'] = 2024
    assert missing_policy_years(payload) == [2024]
    payload['catalog_complete'] = False
    assert missing_policy_years(payload) == [2024, 2025]


@pytest.mark.parametrize('changes', [{'ticker': 'OTHER'}, {'start_year': 2024}, {'as_of': '2026-01-01'}])
def test_disclosure_plan_rejects_mismatched_vsdc_scope(tmp_path, changes):
    payload = {**annual_payload([annual_notice()]), **changes}
    with pytest.raises(ValueError, match='không khớp'):
        collect_disclosures('SYN', 2025, '2026-10-17', {}, tmp_path, payload=payload)


def document_payload(tmp_path):
    payload, _ = source_payload(tmp_path)
    raw = b'%PDF-1.7\nSynthetic attachment, not a financial result'
    sha = hashlib.sha256(raw).hexdigest()
    path = tmp_path/'data/raw/ssc/disclosures'/f'{sha}.pdf'
    path.parent.mkdir(parents=True)
    path.write_bytes(raw)
    ref = {'path': str(path.relative_to(tmp_path)), 'url': 'https://example.invalid/document', 'sha256': sha}
    payload['provenance'].append(ref)
    payload['supplementary_disclosures'] = {'status': 'collected', 'documents': [
        {'document_id': 'ssc-synthetic', 'ticker': 'SYN', 'source': payload['notices'][0]['source'],
         'attachments': [ref], 'profit_years': [], 'policy_status': 'manual_review_required'}], 'errors': []}
    return payload, ref


def test_pdf_provenance_is_verified_and_downloadable_only_from_its_collection(pg, tmp_path):
    payload, ref = document_payload(tmp_path)
    identifier = store_collection(payload, tmp_path, pg)
    with TestClient(create_app(None, ReportReader(pg, tmp_path))) as client:
        response = client.get(f'/api/dividend-collections/{identifier}/sources/{ref["sha256"]}')
        assert response.status_code == 200 and response.content.startswith(b'%PDF-')
        assert response.headers['content-type'] == 'application/pdf'
        assert response.headers['x-content-type-options'] == 'nosniff'
    source_path(tmp_path, ref).write_bytes(b'tampered')
    with pytest.raises(ValueError, match='hash'): store_collection(payload, tmp_path, pg)


@pytest.mark.parametrize('defect', ['issuer', 'missing_reference', 'outside_path', 'duplicate_id'])
def test_supplemental_source_cannot_bypass_issuer_or_hash_checks(pg, tmp_path, defect):
    payload, ref = document_payload(tmp_path)
    document = payload['supplementary_disclosures']['documents'][0]
    if defect == 'issuer': document['ticker'] = 'OTHER'
    if defect == 'missing_reference': payload['provenance'].remove(ref)
    if defect == 'outside_path': ref['path'] = '../outside.pdf'
    if defect == 'duplicate_id': payload['supplementary_disclosures']['documents'].append(document)
    with pytest.raises(ValueError): store_collection(payload, tmp_path, pg)


def test_collected_pdf_is_not_automatically_confirmed_policy_or_zero_dividend():
    source = ledger([notice()], approved=True)
    source['payload']['supplementary_disclosures'] = {'status': 'collected', 'documents': [{'profit_years': []}]}
    output = analyze_history(source, [2025], 'approved')
    requirement = next(r for r in dividend_requirements(output, [2025]) if r['function'] == 'F05.2')
    policy = next(c for c in requirement['source_checks'] if c['field'] == 'policy_document')
    assert policy['status'] == 'manual_review_required' and policy['present_notice_ids'] == []
    assert policy['reason'] == 'policy_terms_require_manual_review'
    assert 'policy_document' not in source['payload']['notices'][0]


def test_subscription_ratio_and_price_never_become_free_share_factor():
    n = parse_notice(html('Thực hiện quyền mua cổ phiếu chào bán cho cổ đông hiện hữu',
                         'Tỷ lệ thực hiện: 5:2\nGiá phát hành: 12.000 đồng/cổ phiếu'), 'SYN')
    assert n['kind'] == 'rights_issue' and n['share_ratio'] is None
    assert n['share_change']['nature'] == 'subscription'
    assert n['share_change']['subscription_ratio']['offered_shares'] == 2
    assert n['share_change']['issue_price_vnd'] == '12000'
    assert n['share_change']['uses_registered_count_as_weighted_average'] is False


def test_paid_and_free_entitlements_are_not_misread_as_one_free_share_ratio():
    n = parse_notice(html('Thực hiện quyền mua cổ phiếu; nhận cổ tức bằng cổ phiếu',
                         'Tỷ lệ thực hiện: 5:2\nTỷ lệ trả cổ tức: 10:1'), 'SYN')
    assert n['kind'] == 'rights_issue' and n['share_ratio'] is None
    assert 'mixed_paid_and_free_share_rights' in n['reasons']


def test_employee_issuance_is_explicit_and_share_counts_do_not_invent_average_shares():
    n = parse_notice(html('Đăng ký bổ sung số lượng cổ phiếu',
                         'Số lượng chứng khoán tăng: 1.000 Cổ phiếu\n'
                         'Số lượng chứng khoán hiện tại: 11.000 Cổ phiếu\nLý do: Phát hành ESOP cho người lao động'), 'SYN')
    assert n['share_change']['nature'] == 'employee_issue'
    assert n['share_change']['additional_shares'] == '1000'
    assert n['share_change']['registered_shares_after'] == '11000'
    assert n['share_ratio'] is None


def test_confirmed_share_event_before_whole_eps_period_does_not_block_later_stable_basis():
    from backend.dividends import analyze_dividends
    from test_dividends import eps_report
    stock = {'notice_id': 'stock', 'kind': 'free_share_issue', 'published_date': '2024-01-10',
             'record_date': '2024-02-01', 'share_ratio': {'factor': '1.2'}, 'components': [],
             'reasons': [], 'parse_status': 'parsed'}
    credit = {'notice_id': 'credit', 'kind': 'share_credit', 'published_date': '2024-02-20',
              'record_date': '2024-02-01', 'credit_date': '2024-03-01', 'trading_date': '2024-03-01',
              'components': [], 'reasons': [], 'parse_status': 'parsed'}
    source = ledger([notice(), stock, credit], approved=True)
    source['review']['resolution']['basis_events'] = {'stock': {'effective_date': '2024-03-01', 'evidence_notice_id': 'stock'}}
    row = analyze_dividends([eps_report()], ledger=source)['history']['years'][0]
    assert row['payout_basis']['status'] == 'verified'
    assert row['payout_basis']['period_start'] == '2025-01-01'
    assert row['payout_percent']['value'] is not None
