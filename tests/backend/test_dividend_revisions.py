"""Revision có nguồn: không sửa raw, không cộng bản đính chính thành đợt mới."""
from copy import deepcopy

import pytest

from backend.dividends.history import analyze_history
from backend.dividends.review import financial_revisions
from backend.extraction.dividends import parse_notice
from backend.storage.dividends import validate_resolution
from test_dividend_history import html, ledger


def cash_source():
    return {**parse_notice(html(text='Tỷ lệ thực hiện: 10% (01 cổ phiếu được nhận 1.000 đồng)'), 'SYN'),
            'notice_id': '1', 'source': {'url': 'https://example.invalid/1', 'sha256': 'a'*64}}


def correction(before, after, identifier='2', published='2026-06-05'):
    return {'notice_id': identifier, 'ticker': 'SYN', 'kind': 'amendment', 'title': 'Synthetic correction',
            'published_date': published, 'reference_dates': ['2026-06-01'], 'components': [],
            'reasons': ['unresolved_amendment'], 'parse_status': 'needs_resolution',
            'source': {'url': 'https://example.invalid/'+identifier, 'sha256': 'b'*64},
            'source_text': f'''Thông tin đã thông báo tại Thông báo số 123/TB-VSDC ngày 01/06/2026:
- {before}
Thông tin điều chỉnh:
- {after}
Các nội dung khác tại Thông báo số 123/TB-VSDC không thay đổi.'''}


AMOUNT = 'Tỷ lệ thực hiện: 10% (01 cổ phiếu được nhận 1.000 đồng)'
NEW_AMOUNT = 'Tỷ lệ thực hiện: 12% (01 cổ phiếu được nhận 1.200 đồng)'


@pytest.mark.parametrize('vsdc_date, expected', [(None, '2026-06-19'), ('2026-06-19', '2026-06-19'), ('2026-06-18', None)])
def test_fixed_sources_relink_revision_with_cafef_and_never_substitute_vsdc_date(vsdc_date, expected):
    from backend.dividends.sources import legacy_dividend_source_policy as dividend_source_policy
    from backend.extraction.market_events import parse_history, apply_market_dates
    from test_market_events import history as cafef_history
    original = cash_source()
    original['ex_date'] = vsdc_date
    if vsdc_date:
        original['source_text'] += '\nNgày giao dịch không hưởng quyền: ' + '/'.join(reversed(vsdc_date.split('-')))
    source = ledger([original, correction(AMOUNT, NEW_AMOUNT)], approved=True)
    source['payload']['data_source_policy'] = dividend_source_policy()
    source['payload']['market_event_supplement'] = {'status': 'collected',
        'source': {'provider': 'cafef', 'url': 'https://cafef.vn/source', 'sha256': 'c'*64},
        'events': parse_history(cafef_history('- <b>19/06/2026</b>: Cổ tức bằng Tiền, tỷ lệ 12%'), 'SYN')}
    apply_market_dates(source['payload'])
    before = deepcopy(source)
    history = analyze_history(source, [2025], 'preview')
    current = next(n for n in history['timeline'] if n['notice_id'] == '1')
    assert current['total_dps_vnd'] == '1200' and current['ex_date'] == expected
    assert current['vsdc_ex_date'] == vsdc_date
    if expected:
        assert current['ex_date_source']['provider'] == 'cafef'
    else:
        assert not current.get('ex_date_source')
    assert source == before


def test_cash_revision_recalculates_once_and_retains_both_sources():
    source = ledger([cash_source(), correction(AMOUNT, NEW_AMOUNT)], approved=True)
    before = deepcopy(source)
    history = analyze_history(source, [2025], 'approved')
    assert history['years'][0]['annual_dps']['value'] == '1200'
    assert len(history['years'][0]['components']) == 1
    component = history['years'][0]['components'][0]
    assert component['notice_id'] == '1' and component['revision_notice_ids'] == ['2']
    assert component['source'] != component['revision_sources'][0]
    cash = next(n for n in history['timeline'] if n['notice_id'] == '1')
    assert cash['original_values']['total_dps_vnd'] == '1000'
    assert cash['total_dps_vnd'] == '1200' and cash['source_text'] == before['payload']['notices'][0]['source_text']
    assert source == before
    amendment = next(n for n in history['timeline'] if n['notice_id'] == '2')
    assert 'unresolved_amendment' in amendment['reasons']
    assert 'unresolved_amendment' not in amendment['effective_reasons']


def test_preview_reads_corrected_amount_but_does_not_create_approval_or_coverage():
    source = ledger([cash_source(), correction(AMOUNT, NEW_AMOUNT)])
    row = analyze_history(source, [2025], 'preview')['years'][0]
    assert row['known_dps']['value'] == '1200'
    assert row['annual_dps']['reason'] == 'annual_coverage_not_confirmed'
    assert row['payout_percent']['value'] is None and source['review'] is None


def test_record_date_revision_rebuilds_components_not_a_second_entitlement():
    source = ledger([cash_source(), correction('Ngày đăng ký cuối cùng: 20/06/2026',
                                              'Ngày đăng ký cuối cùng: 25/06/2026')], approved=True)
    row = analyze_history(source, [2025], 'approved')['years'][0]
    assert row['annual_dps']['value'] == '1000'
    assert row['components'][0]['record_date'] == '2026-06-25'


def test_revision_chain_uses_current_before_value_not_initial_amount():
    final = 'Tỷ lệ thực hiện: 15% (01 cổ phiếu được nhận 1.500 đồng)'
    source = ledger([cash_source(), correction(NEW_AMOUNT, final, '3', '2026-06-10'),
                     correction(AMOUNT, NEW_AMOUNT)], approved=True)
    row = analyze_history(source, [2025], 'approved')['years'][0]
    assert row['annual_dps']['value'] == '1500'
    assert row['components'][0]['revision_notice_ids'] == ['2', '3']


@pytest.mark.parametrize('defect', ['wrong_before', 'bad_sum', 'unknown_text', 'no_unchanged_clause',
                                   'ambiguous_target', 'duplicate_before', 'payment_before_record'])
def test_unproven_or_inconsistent_revision_stays_blocked(defect):
    original, amendment = cash_source(), correction(AMOUNT, NEW_AMOUNT)
    notices = [original, amendment]
    if defect == 'wrong_before': amendment['source_text'] = amendment['source_text'].replace(AMOUNT, 'Số tiền: 900 đồng')
    if defect == 'bad_sum': amendment['source_text'] = amendment['source_text'].replace('12%', '13%')
    if defect == 'unknown_text': amendment['source_text'] = amendment['source_text'].replace(NEW_AMOUNT, 'Hủy đợt này và thực hiện quyền khác')
    if defect == 'no_unchanged_clause': amendment['source_text'] = amendment['source_text'].replace('không thay đổi', 'cũng điều chỉnh')
    if defect == 'ambiguous_target': notices.append({**deepcopy(original), 'notice_id': '3'})
    if defect == 'duplicate_before': original['source_text'] += '\n' + AMOUNT
    if defect == 'payment_before_record': amendment = correction('Ngày đăng ký cuối cùng: 20/06/2026', 'Ngày đăng ký cuối cùng: 20/08/2026'); notices[1] = amendment
    output = analyze_history(ledger(notices, approved=True), [2025], 'approved')
    assert output['automatic_revision_amendments'] == {}
    assert output['years'][0]['annual_dps']['value'] is None


def test_two_revisions_same_day_have_no_invented_order():
    source = ledger([cash_source(), correction(AMOUNT, NEW_AMOUNT), correction(AMOUNT, NEW_AMOUNT, '3')])
    assert financial_revisions(source['payload'])[0] == {}


def test_broken_later_revision_blocks_total_even_if_first_revision_was_verified():
    source = ledger([cash_source(), correction(AMOUNT, NEW_AMOUNT),
                     correction(AMOUNT, NEW_AMOUNT, '3', '2026-06-10')], approved=True)
    row = analyze_history(source, [2025], 'approved')['years'][0]
    assert row['annual_dps']['reason'] == 'unresolved_amendment'
    assert row['unresolved_notices'] == ['3']


def test_canceled_original_does_not_resurrect_via_revision():
    source = ledger([cash_source(), correction(AMOUNT, NEW_AMOUNT)])
    revisions, effective = financial_revisions(source['payload'], canceled={'1'})
    assert revisions == effective == {}


def test_schedule_and_amount_revision_share_one_chronological_effective_text():
    source = ledger([cash_source(), correction(AMOUNT, NEW_AMOUNT),
                     correction('Ngày thanh toán: 15/07/2026', 'Ngày thanh toán: 20/07/2026', '3', '2026-06-10')], approved=True)
    history = analyze_history(source, [2025], 'approved')
    cash = next(n for n in history['timeline'] if n['notice_id'] == '1')
    assert cash['total_dps_vnd'] == '1200' and cash['scheduled_payment_date'] == '2026-07-20'
    assert cash['revision_notice_ids'] == ['2', '3']


def test_revision_can_reference_previous_correction_with_a_unique_proven_chain():
    second = correction(NEW_AMOUNT, 'Tỷ lệ thực hiện: 14% (01 cổ phiếu được nhận 1.400 đồng)', '3', '2026-06-10')
    second['source_text'] = second['source_text'].replace('ngày 01/06/2026', 'ngày 05/06/2026')
    second['reference_dates'] = ['2026-06-05']
    output = analyze_history(ledger([cash_source(), second, correction(AMOUNT, NEW_AMOUNT)], approved=True), [2025], 'approved')
    assert output['years'][0]['annual_dps']['value'] == '1400'
    assert output['automatic_revision_amendments']['3']['referenced_notice_id'] == '2'


def test_changed_profit_year_moves_component_instead_of_keeping_both_years():
    original = cash_source()
    amendment = correction('Trả cổ tức năm 2025 bằng tiền', 'Trả cổ tức năm 2024 bằng tiền')
    output = analyze_history(ledger([original, amendment], approved=True), [2024, 2025], 'approved')
    assert output['years'][0]['annual_dps']['value'] == '1000'
    assert output['years'][1]['known_dps']['reason'] == 'no_cash_notice_not_zero'


def test_stock_ratio_correction_is_reparsed_and_still_requires_basis_confirmation():
    original = {**parse_notice(html('Trả cổ tức năm 2025 bằng cổ phiếu', 'Tỷ lệ thực hiện: 10:1'), 'SYN'),
                'notice_id': '1', 'source': {'url': 'https://example.invalid/1', 'sha256': 'a'*64}}
    correction_notice = correction('Tỷ lệ thực hiện: 10:1', 'Tỷ lệ thực hiện: 10:2')
    output = analyze_history(ledger([original, correction_notice]), [2025], 'preview')
    stock = next(n for n in output['timeline'] if n['notice_id'] == '1')
    assert stock['share_ratio']['factor'] == '1.2'
    assert stock['basis_effective_date'] is None
    assert output['basis_events'][0]['confirmed'] is None


def cancellation(identifier, published, target_published):
    return {'notice_id': identifier, 'kind': 'amendment', 'published_date': published,
            'title': 'Synthetic cancellation', 'components': [], 'reasons': ['unresolved_amendment'],
            'parse_status': 'needs_resolution', 'source_text': f'Hủy Thông báo số 123/TB-VSDC ngày {target_published}.'}


def test_canceling_financial_revision_restores_original_instead_of_canceling_dividend():
    source = ledger([cash_source(), correction(AMOUNT, NEW_AMOUNT), cancellation('3', '2026-06-10', '05/06/2026')], approved=True)
    source['review']['resolution']['amendments'] = {'3': {'target_id': '2', 'action': 'cancel'}}
    validate_resolution(source['payload'], source['review']['resolution'])
    output = analyze_history(source, [2025], 'approved')
    assert output['years'][0]['annual_dps']['value'] == '1000'
    assert next(n for n in output['timeline'] if n['notice_id'] == '2')['effective_status'] == 'canceled'
    assert source['payload']['notices'][1]['source_text'].endswith('không thay đổi.')


def test_canceling_cancellation_restores_applicable_revision_in_causal_order():
    source = ledger([cash_source(), correction(AMOUNT, NEW_AMOUNT), cancellation('3', '2026-06-10', '05/06/2026'),
                     cancellation('4', '2026-06-15', '10/06/2026')], approved=True)
    source['review']['resolution']['amendments'] = {
        '3': {'target_id': '2', 'action': 'cancel'}, '4': {'target_id': '3', 'action': 'cancel'}}
    validate_resolution(source['payload'], source['review']['resolution'])
    output = analyze_history(source, [2025], 'approved')
    assert output['years'][0]['annual_dps']['value'] == '1200'
    assert output['years'][0]['unresolved_notices'] == []


def test_cancellation_same_day_as_revision_cannot_invent_causal_order():
    source = ledger([cash_source(), correction(AMOUNT, NEW_AMOUNT), cancellation('3', '2026-06-05', '05/06/2026')], approved=True)
    with pytest.raises(ValueError, match='thứ tự ngày'):
        validate_resolution(source['payload'], {'amendments': {'3': {'target_id': '2', 'action': 'cancel'}}})


def test_changing_cash_label_without_actual_amount_still_cannot_repair_entitlement():
    original = {**parse_notice(html('Chi trả cổ tức năm 2025',
                 'Tỷ lệ thực hiện: 12%/cổ phiếu (01 cổ phiếu nhận được 01 quyền)'), 'SYN'),
                'notice_id': '1', 'source': {'url': 'https://example.invalid/1', 'sha256': 'a'*64}}
    amendment = correction('Lý do mục đích:\nChi trả cổ tức năm 2025',
                           'Lý do mục đích:\nChi trả cổ tức bằng tiền năm 2025')
    output = analyze_history(ledger([original, amendment], approved=True), [2025], 'approved')
    assert output['automatic_revision_amendments'] == {}


def test_ratio_corrected_from_missing_value_can_be_reviewed_with_effective_source():
    original = {**parse_notice(html('Trả cổ tức năm 2025 bằng cổ phiếu', 'Tỷ lệ thực hiện: chưa công bố'), 'SYN'),
                'notice_id': '1', 'source': {'url': 'https://example.invalid/1', 'sha256': 'a'*64}}
    amended = correction('Tỷ lệ thực hiện: chưa công bố', 'Tỷ lệ thực hiện: 10:1')
    source = ledger([original, amended])
    validate_resolution(source['payload'], {'basis_complete': True, 'basis_events': {
        '1': {'effective_date': '2026-06-20', 'evidence_notice_id': '1'}}})


def test_multiple_corrected_fields_need_not_be_adjacent_in_original_but_each_must_match():
    original = {**parse_notice(html('Chi trả cổ tức năm 2025',
                 'Tỷ lệ thực hiện: 12%/cổ phiếu (01 cổ phiếu nhận được 01 quyền)'), 'SYN'),
                'notice_id': '1', 'source': {'url': 'https://example.invalid/1', 'sha256': 'a'*64}}
    amended = correction('Lý do và mục đích: Chi trả cổ tức năm 2025\n'
                         'Tỷ lệ thực hiện: 12%/cổ phiếu (01 cổ phiếu nhận được 01 quyền)',
                         'Lý do và mục đích: Chi trả cổ tức bằng tiền năm 2025\n'
                         'Tỷ lệ thực hiện: 12%/cổ phiếu (01 cổ phiếu được nhận 1.200 đồng)')
    source = ledger([original, amended], approved=True)
    output = analyze_history(source, [2025], 'approved')
    assert output['years'][0]['annual_dps']['value'] == '1200'
    cash = next(n for n in output['timeline'] if n['notice_id'] == '1')
    assert cash['record_date'] == '2026-06-20'
    assert 'Mệnh giá: 10.000 đồng' in cash['effective_source_text']


def test_negated_cash_purpose_does_not_get_treated_as_positive_cash_entitlement():
    amended = correction('Trả cổ tức năm 2025 bằng tiền', 'Không trả cổ tức năm 2025 bằng tiền')
    output = analyze_history(ledger([cash_source(), amended], approved=True), [2025], 'approved')
    assert output['automatic_revision_amendments'] == {}
    assert output['years'][0]['annual_dps']['reason'] == 'unresolved_amendment'


def test_formal_official_letter_reference_is_not_confused_with_issuer_request_date():
    amended = correction('Ngày thanh toán: 15/07/2026', 'Ngày thanh toán: 20/07/2026')
    amended['source_text'] = amended['source_text'].replace('Thông báo số', 'Công văn số').replace('Ngày thanh toán:', 'Thời gian thanh toán:')
    output = analyze_history(ledger([cash_source(), amended]), [2025], 'preview')
    assert output['automatic_payment_amendments']['2']['target_id'] == '1'
    assert next(n for n in output['timeline'] if n['notice_id'] == '1')['scheduled_payment_date'] == '2026-07-20'
