"""Phân biệt quyền cổ phiếu, thiếu quyền tiền mặt và EPS nguồn bằng 0."""
from copy import deepcopy

import pytest

from backend.dividends.history import analyze_history, stock_dividends_for_year
from backend.dividends import analyze_dividends, basic_eps
from test_dividend_history import ledger, notice
from test_dividends import eps_report
from backend.storage.dividends import validate_resolution, store_collection, review_collection, read_collection
from test_dividend_history import pg


def stock(title='Trả cổ tức năm 2024 bằng cổ phiếu'):
    return {'notice_id': 'stock', 'title': 'SYN: '+title, 'kind': 'free_share_issue',
            'published_date': '2025-06-03', 'record_date': '2025-06-27',
            'parse_status': 'needs_resolution', 'reasons': [], 'components': [],
            'share_ratio': {'raw': 'Tỷ lệ thực hiện: 20%', 'factor': '1.2'},
            'source': {'url': 'https://example.invalid/stock', 'sha256': 'b'*64}}


def test_stock_only_year_keeps_actual_evidence_without_manufacturing_cash_zero():
    source = ledger([stock(), notice(year=2025)], approved=True)
    original = deepcopy(source)
    rows = analyze_history(source, [2024, 2025], 'preview')['years']
    assert rows[0]['stock_dividend_notices'][0]['notice_id'] == 'stock'
    assert rows[0]['known_dps']['reason'] == 'no_cash_notice_not_zero'
    assert rows[0]['known_dps']['value'] is None
    assert rows[0]['annual_dps']['value'] is None
    assert rows[1]['stock_dividend_notices'] == []
    assert source == original


def test_publication_year_and_bonus_issue_do_not_become_dividend_profit_year():
    n = stock()
    assert stock_dividends_for_year([n], 2025) == []
    n['title'] = 'SYN: Nhận cổ phiếu phát hành tăng vốn từ nguồn vốn chủ sở hữu năm 2024'
    assert stock_dividends_for_year([n], 2024) == []


def test_mixed_year_notice_matches_stock_purpose_not_the_cash_year():
    n = stock('Trả cổ tức năm 2023 bằng tiền và trả cổ tức năm 2024 bằng cổ phiếu')
    n['kind'] = 'mixed'
    assert stock_dividends_for_year([n], 2023) == []
    assert stock_dividends_for_year([n], 2024)[0]['source']['url'] == n['source']['url']


@pytest.mark.parametrize('mode', ['approved', 'preview'])
def test_zero_eps_is_kept_as_source_value_with_explicit_warning_and_no_payout(mode):
    r = eps_report(value='0')
    original = deepcopy(r)
    eps = basic_eps(r, mode)
    assert eps['value'] == '0'
    assert eps['warnings'] == ['zero_basic_eps_in_ssc']
    assert eps['evidence']['columns'][0]['raw_value'] == '0'
    row = analyze_dividends([r], mode=mode, ledger=ledger(approved=True))['history']['years'][0]
    assert row['payout_percent']['reason'] == 'nonpositive_denominator'
    assert row['payout_percent']['value'] is None
    assert r == original


def test_zero_warning_does_not_turn_missing_or_nonzero_eps_into_zero():
    assert basic_eps(eps_report(value=''), 'preview')['value'] is None
    assert basic_eps(eps_report(value='500'), 'preview')['warnings'] == []


def zero_cash_ledger():
    source = ledger([stock()], approved=True)
    source['review']['resolution']['basis_complete'] = False
    ref = {'url': 'https://example.invalid/resolution.pdf', 'sha256': 'c'*64}
    source['payload']['provenance'] = [ref]
    source['payload']['supplementary_disclosures'] = {'documents': [
        {'document_id': 'ssc-resolution', 'ticker': 'SYN', 'report_type': 'Nghị quyết ĐHĐCĐ',
         'title': 'Synthetic resolution', 'published_date': '2025-04-17', 'attachments': [ref]}]}
    source['review']['resolution']['annual_cash_policies'] = {'2024': {
        'decision': 'no_cash_dividend', 'document_id': 'ssc-resolution', 'attachment_sha256': 'c'*64}}
    return source


@pytest.mark.parametrize('mode', ['approved', 'preview'])
def test_approved_no_cash_policy_creates_evidenced_zero_without_fabricating_share_factor(mode):
    source = zero_cash_ledger()
    original = deepcopy(source)
    validate_resolution(source['payload'], source['review']['resolution'])
    output = analyze_dividends([eps_report(year=2024)], mode=mode, ledger=source)
    row = output['history']['years'][0]
    assert row['known_dps']['value'] == row['annual_dps']['value'] == row['reference_dps']['value'] == '0'
    assert row['no_cash_policy']['verification_method'] == 'manual_source_review'
    assert row['basis_chain'] == []
    assert row['payout_basis']['method'] == 'reviewed_no_cash_policy'
    assert row['payout_percent']['value'] == '0'
    assert not source['review']['resolution']['basis_complete']
    assert source == original


@pytest.mark.parametrize('defect', ['no_review', 'rejected', 'wrong_document', 'wrong_hash', 'wrong_issuer', 'no_coverage', 'after_cutoff'])
def test_no_cash_claim_needs_approved_review_and_exact_source_proof(defect):
    source = zero_cash_ledger()
    resolution = source['review']['resolution']
    doc = source['payload']['supplementary_disclosures']['documents'][0]
    if defect == 'no_review': source['review'] = None
    if defect == 'rejected': source['review']['decision'] = 'rejected'
    if defect == 'wrong_document': resolution['annual_cash_policies']['2024']['document_id'] = 'other'
    if defect == 'wrong_hash': resolution['annual_cash_policies']['2024']['attachment_sha256'] = 'd'*64
    if defect == 'wrong_issuer': doc['ticker'] = 'OTHER'
    if defect == 'no_coverage': resolution['complete_years'] = []
    if defect == 'after_cutoff': doc['published_date'] = '2027-01-01'
    row = analyze_history(source, [2024], 'preview')['years'][0]
    assert row['known_dps']['value'] is None and row['no_cash_policy'] is None
    if defect not in {'no_review', 'rejected'}:
        with pytest.raises(ValueError): validate_resolution(source['payload'], resolution)


def test_no_cash_policy_cannot_overwrite_cash_event_or_ignore_unresolved_notice():
    source = zero_cash_ledger()
    source['payload']['notices'].append(notice(year=2024))
    with pytest.raises(ValueError, match='mâu thuẫn'): validate_resolution(source['payload'], source['review']['resolution'])
    row = analyze_history(source, [2024], 'preview')['years'][0]
    assert row['known_dps']['value'] == '1000' and row['no_cash_policy'] is None
    source['payload']['notices'][-1]['components'] = []
    source['payload']['notices'][-1]['reasons'] = ['unresolved_profit_year_components']
    assert analyze_history(source, [2024], 'preview')['years'][0]['known_dps']['value'] is None


def test_evidenced_cash_zero_does_not_allow_payout_with_zero_or_missing_eps():
    for eps in ['0', '']:
        row = analyze_dividends([eps_report(year=2024, value=eps)], mode='preview', ledger=zero_cash_ledger())['history']['years'][0]
        assert row['annual_dps']['value'] == '0'
        assert row['payout_percent']['value'] is None


def test_no_cash_review_persists_exact_attachment_and_replays_without_changing_raw(pg, tmp_path):
    from test_dividend_disclosures import document_payload
    payload, attachment = document_payload(tmp_path)
    payload['notices'][0].update(kind='free_share_issue', title='SYN: Trả cổ tức năm 2025 bằng cổ phiếu',
                                 components=[], share_ratio={'factor': '1.1', 'raw': '10:1'})
    document = payload['supplementary_disclosures']['documents'][0]
    document.update(report_type='Nghị quyết ĐHĐCĐ', title='Synthetic resolution', published_date='2026-04-17')
    original = deepcopy(payload)
    identifier = store_collection(payload, tmp_path, pg)
    resolution = {'complete_years': [2025], 'basis_complete': False, 'annual_cash_policies': {'2025': {
        'decision': 'no_cash_dividend', 'document_id': document['document_id'], 'attachment_sha256': attachment['sha256']}}}
    decision = review_collection(pg, identifier, 0, 'approved', 'Synthetic reviewer', 'Synthetic manual document verification', resolution)
    with pg() as db:
        loaded = read_collection(db, 'SYN', identifier)
    row = analyze_history(loaded, [2025], 'approved')['years'][0]
    assert row['annual_dps']['value'] == '0'
    assert row['no_cash_policy']['source']['sha256'] == attachment['sha256']
    assert loaded['review_revision'] == decision['id']
    assert loaded['payload'] == original
    review_collection(pg, identifier, decision['id'], 'rejected', 'Synthetic reviewer', 'Synthetic withdrawal', {})
    with pg() as db:
        loaded = read_collection(db, 'SYN', identifier)
    assert analyze_history(loaded, [2025], 'preview')['years'][0]['annual_dps']['value'] is None


def test_proposed_resolution_cannot_be_evidence_of_final_no_cash_policy():
    source = zero_cash_ledger()
    source['payload']['supplementary_disclosures']['documents'][0]['title'] = 'Nghị quyết HĐQT thông qua nội dung trình ĐHĐCĐ'
    with pytest.raises(ValueError): validate_resolution(source['payload'], source['review']['resolution'])
    assert analyze_history(source, [2024], 'preview')['years'][0]['annual_dps']['value'] is None
