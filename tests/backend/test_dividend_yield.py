"""Lợi suất cổ tức tiền mặt trên giá người dùng nhập; dữ liệu tổng hợp, không phải số thật."""
import pytest

from backend.dividends.dividend_yield import dividend_yield


def history(components=(), basis=(), years=(), as_of='2026-12-01'):
    return {'cash_components': list(components), 'basis_events': list(basis), 'years': list(years),
            'catalog': {'as_of': as_of}}


def cash(notice, record, dps, status='approved', year=2026):
    return {'notice_id': notice, 'record_date': record, 'dps_vnd': dps, 'review_status': status, 'profit_year': year}


def test_without_a_price_nothing_is_guessed():
    result = dividend_yield(history([cash('a', '2026-10-01', '1000')]), None, '2026-12-01', 'approved')
    assert result['status'] == 'needs_price' and result['trailing_12m'] is None and result['years'] == []
    # Không giá thì không gắn ngày hôm nay, để snapshot không tự đổi theo ngày.
    assert dividend_yield(history(), None, None, 'approved')['price_date'] is None


def test_trailing_window_uses_record_date_and_excludes_older_payments():
    data = history([cash('old', '2025-11-30', '700', year=2024), cash('a', '2025-12-02', '1000', year=2025),
                    cash('b', '2026-11-30', '1500')])
    result = dividend_yield(data, '50000', '2026-12-01', 'approved')['trailing_12m']
    assert result['status'] == 'available'
    assert result['notice_ids'] == ['a', 'b'] and result['dps_vnd'] == '2500'
    assert result['value_percent'] == '5'


def test_unapproved_notices_are_left_out_in_approved_mode_but_flagged():
    data = history([cash('a', '2026-06-01', '1000'), cash('b', '2026-11-01', '500', status='pending_review')])
    approved = dividend_yield(data, '20000', '2026-12-01', 'approved')['trailing_12m']
    assert approved['dps_vnd'] == '1000' and approved['status'] == 'partial'
    assert approved['excluded_notice_ids'] == ['b'] and 'unapproved_cash_notices_in_window' in approved['warnings']
    preview = dividend_yield(data, '20000', '2026-12-01', 'preview')['trailing_12m']
    assert preview['dps_vnd'] == '1500' and preview['status'] == 'available'


def bonus(notice, record, factor='1.1', status='approved', kind='free_share_issue'):
    return {'notice_id': notice, 'kind': kind, 'record_date': record, 'review_status': status,
            'share_ratio': {'factor': factor} if factor else None}


def test_cash_paid_before_a_bonus_issue_is_divided_by_the_bonus_factor():
    # 1.100 đồng chốt trước đợt thưởng 10 %: trên cổ phiếu hiện tại chỉ còn 1.000 đồng.
    data = history([cash('a', '2026-06-01', '1100'), cash('b', '2026-10-01', '500')],
                   basis=[bonus('bonus', '2026-09-22')])
    result = dividend_yield(data, '30000', '2026-12-01', 'approved')['trailing_12m']
    assert result['status'] == 'available' and result['dps_vnd'] == '1500'
    assert result['value_percent'] == '5' and result['basis_event_ids'] == ['bonus']


def test_cash_and_bonus_on_the_same_record_date_count_the_cash_on_old_shares():
    data = history([cash('mixed', '2026-06-01', '1100')], basis=[bonus('mixed', '2026-06-01', kind='mixed')])
    assert dividend_yield(data, '10000', '2026-12-01', 'approved')['trailing_12m']['dps_vnd'] == '1000'


def test_unreviewed_or_unsupported_share_events_block_instead_of_guessing():
    for event in [bonus('x', '2026-09-22', status='pending_review'), bonus('x', '2026-09-22', factor=None),
                  bonus('x', '2026-09-22', kind='rights_issue')]:
        data = history([cash('a', '2026-06-01', '1000')], basis=[event])
        result = dividend_yield(data, '100000', '2026-12-01', 'approved')['trailing_12m']
        assert result['status'] == 'unavailable' and result['reason'] == 'unresolved_share_basis_event'
        assert result['value_percent'] is None and result['blocking_event_ids'] == ['x']
    preview = history([cash('a', '2026-06-01', '1100')], basis=[bonus('x', '2026-09-22', status='pending_review')])
    assert dividend_yield(preview, '100000', '2026-12-01', 'preview')['trailing_12m']['dps_vnd'] == '1000'
    registration = history([cash('a', '2026-06-01', '1000')],
                           basis=[{'notice_id': 'paper', 'kind': 'share_registration', 'record_date': '2026-09-22'}])
    assert dividend_yield(registration, '100000', '2026-12-01', 'approved')['trailing_12m']['dps_vnd'] == '1000'


def test_collection_older_than_the_price_date_is_partial():
    data = history([cash('a', '2026-06-01', '1000')], as_of='2026-10-01')
    result = dividend_yield(data, '100000', '2026-12-01', 'approved')['trailing_12m']
    assert result['status'] == 'partial' and 'collection_older_than_price_date' in result['warnings']


def test_profit_year_yield_uses_the_reference_basis_dps_and_keeps_missing_years_blank():
    years = [{'year': 2024, 'reference_dps': {'value': '4350', 'calculation_scope': 'confirmed_annual'}},
             {'year': 2025, 'reference_dps': {'value': None, 'reason': 'unresolved_share_basis_event'}}]
    rows = dividend_yield(history(years=years), '60000', '2026-12-01', 'approved')['years']
    assert rows[0]['value_percent'] == '7.25' and rows[0]['calculation_scope'] == 'confirmed_annual'
    assert rows[1]['value_percent'] is None and rows[1]['reason'] == 'unresolved_share_basis_event'


def test_price_must_be_positive():
    with pytest.raises(ValueError):
        dividend_yield(history(), '0', '2026-12-01', 'approved')


def test_request_accepts_a_price_only_for_dividend_analysis():
    from pydantic import ValidationError
    from backend.api.schemas import AnalyticsRequest
    accepted = AnalyticsRequest(kind='dividend', run_ids=[1], reference_price_vnd='61500')
    assert accepted.analyze_arguments()['reference_price_vnd'] == '61500'
    assert 'reference_price_vnd' not in AnalyticsRequest(kind='dividend', run_ids=[1]).analyze_arguments()
    for kind, price in [('analysis', '61500'), ('dividend', '0'), ('dividend', '-5'), ('dividend', '1.5')]:
        with pytest.raises(ValidationError):
            AnalyticsRequest(kind=kind, run_ids=[1], reference_price_vnd=price)


def test_profit_year_dps_is_moved_from_the_reference_basis_to_the_price_date():
    years = [{'year': 2025, 'reference_dps': {'value': '2200', 'calculation_scope': 'confirmed_annual'}},
             {'year': 2024, 'reference_dps': {'value': '0', 'calculation_scope': 'confirmed_annual'}}]
    data = {**history(years=years, basis=[bonus('bonus', '2026-08-01')]),
            'reference_basis_date': '2026-06-29', 'reference_basis': {'kind': 'cash_entitlement'}}
    rows = dividend_yield(data, '50000', '2026-12-01', 'approved')['years']
    assert rows[0]['dps_vnd'] == '2000' and rows[0]['source_dps_vnd'] == '2200'
    assert rows[0]['value_percent'] == '4' and rows[0]['basis_event_ids'] == ['bonus']
    # Không trả tiền mặt đã xác nhận vẫn là 0 % sau thưởng cổ phiếu.
    assert rows[1]['value_percent'] == '0'
    pending = {**data, 'basis_events': [bonus('bonus', '2026-08-01', status='pending_review')]}
    blocked = dividend_yield(pending, '50000', '2026-12-01', 'approved')['years'][0]
    assert blocked['value_percent'] is None and blocked['reason'] == 'unresolved_share_basis_event'
