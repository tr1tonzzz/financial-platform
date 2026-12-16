"""Sự kiện tổng hợp không thay chứng từ chính thức hoặc tự xác nhận tổng năm."""
from copy import deepcopy

import pytest

from backend.extraction.market_events import parse_history, apply_market_dates
from backend.storage.legacy_market_sources import validate_supplement


def history(rows=None, ticker='SYN', legends=True):
    rows = rows or '- <b>18/06/2025</b>: Cổ tức bằng Tiền, tỷ lệ 10%<br>'
    legend = ('Ngày hiển thị là ngày GD không hưởng quyền<br>Ngày hiển thị là ngày phát hành' if legends else '')
    return (f'<div id="symbolbox">{ticker}</div><div class="tt"><a>Lịch sử trả cổ tức chia thưởng và tăng vốn »</a>'
            f'<div class="tooltip"><div class="middle">{rows}</div><div class="bottom">{legend}</div></div></div>').encode()


def payload():
    return {'ticker': 'SYN', 'start_year': 2025, 'end_year': 2025, 'as_of': '2026-10-20', 'provenance': [],
            'notices': [{'notice_id': '1', 'ticker': 'SYN', 'kind': 'cash_dividend',
                'published_date': '2025-06-01', 'record_date': '2025-06-20', 'ex_date': None,
                'par_value_vnd': '10000', 'total_dps_vnd': '1000',
                'source_text': 'synthetic official text', 'components': [{'profit_year': 2024, 'dps_vnd': '1000'}]}]}


def prepared(raw=None):
    p = payload()
    p['market_event_supplement'] = {'status': 'collected', 'source': {'url': 'https://cafef.vn/source', 'sha256': 'a'*64},
                                     'events': parse_history(raw or history(), 'SYN')}
    return p


def test_dates_have_explicit_kind_and_never_become_profit_or_payment_year():
    events = parse_history(history('- <b>18/06/2025</b>: Thưởng bằng Cổ phiếu, tỷ lệ 20%<br>'
                                  'Cổ tức bằng Tiền, tỷ lệ 10%<br>'
                                  '- <font><b>01/07/2025</b>: Phát hành cho CBCNV 1.000</font><br>'), 'SYN')
    assert [e['kind'] for e in events] == ['free_share_issue', 'cash_dividend', 'unsupported_corporate_action']
    assert [e['date_kind'] for e in events] == ['ex_date', 'ex_date', 'issue_date']
    assert events[0]['date'] == events[1]['date'] == '2025-06-18'
    assert all(e['profit_year'] is None and e['scheduled_payment_date'] is None and e['confirmed_paid_at'] is None for e in events)


@pytest.mark.parametrize('raw', [history(ticker='OTHER'), history(legends=False), history('unknown row'),
                                history('- <b>32/06/2025</b>: Cổ tức bằng Tiền, tỷ lệ 10%'),
                                history('- <b>18/06/2025</b>: Cổ tức bằng Tiền')])
def test_invalid_identity_layout_dates_or_amounts_never_pass_as_complete(raw):
    with pytest.raises(ValueError):
        parse_history(raw, 'SYN')


def test_unique_match_keeps_official_text_amounts_and_profit_year():
    p = prepared()
    before = deepcopy(p['notices'][0])
    apply_market_dates(p)
    actual = p['notices'][0]
    assert actual['ex_date'] == '2025-06-18'
    assert actual['ex_date_source']['provider'] == 'cafef'
    assert {k: actual[k] for k in before if k != 'ex_date'} == {k: v for k, v in before.items() if k != 'ex_date'}
    assert 'review' not in p and 'annual_cash_policies' not in p


@pytest.mark.parametrize('mutation', ['duplicate_notice', 'duplicate_event', 'different_ratio', 'after_record', 'before_publication'])
def test_ambiguous_or_incompatible_sources_do_not_fill_date(mutation):
    p = prepared()
    n = p['notices'][0]
    e = p['market_event_supplement']['events'][0]
    if mutation == 'duplicate_notice': p['notices'].append({**deepcopy(n), 'notice_id': '2'})
    elif mutation == 'duplicate_event': p['market_event_supplement']['events'].append(deepcopy(e))
    elif mutation == 'different_ratio': e['percent'] = '15'
    elif mutation == 'after_record': e['date'] = '2025-06-21'
    else: e['date'] = '2025-05-31'
    apply_market_dates(p)
    assert n['ex_date'] is None


def test_conflict_retains_official_date_and_is_reported():
    p = prepared()
    p['notices'][0]['ex_date'] = '2025-06-19'
    apply_market_dates(p)
    assert p['notices'][0]['ex_date'] == '2025-06-19'
    assert p['market_event_supplement']['conflicts'][0]['cafef_date'] == '2025-06-18'


def test_cash_and_stock_same_day_link_to_one_mixed_notice():
    p = prepared(history('- <b>18/06/2025</b>: Cổ tức bằng Cổ phiếu, tỷ lệ 20%<br>Cổ tức bằng Tiền, tỷ lệ 10%<br>'))
    p['notices'][0].update(kind='mixed', share_ratio={'factor': '1.2'})
    apply_market_dates(p)
    assert len(p['notices'][0]['ex_date_source']['event_ids']) == 2


def historical_payload(tmp_path, p, raw=None):
    """Build synthetic archived evidence; this is not a live-source collector."""
    import hashlib
    from backend.dividends.sources import legacy_dividend_source_policy
    raw = raw or history()
    sha = hashlib.sha256(raw).hexdigest()
    path = tmp_path/'data/raw/cafef'/f'{sha}.html'
    path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(raw)
    ref = {'provider':'cafef', 'url':'https://cafef.vn/source', 'sha256':sha, 'path':str(path.relative_to(tmp_path))}
    p['provenance'].append(ref)
    p['data_source_policy'] = legacy_dividend_source_policy()
    p['market_event_supplement'] = {'status':'collected', 'provider':'cafef', 'source':ref,
        'events':parse_history(raw, p['ticker']), 'requested_notice_ids':[n['notice_id'] for n in p['notices']]}
    apply_market_dates(p)
    return p


def collected(tmp_path, monkeypatch):
    return historical_payload(tmp_path, payload())


@pytest.mark.parametrize('tamper', [None, 'raw', 'event', 'date', 'proof', 'missing_ref', 'linked', 'unresolved', 'conflicts', 'policy'])
def test_supplement_is_reparsed_and_relinked_before_database_write(tmp_path, monkeypatch, tamper):
    p = collected(tmp_path, monkeypatch)
    if tamper == 'raw': (tmp_path/p['market_event_supplement']['source']['path']).write_bytes(b'changed')
    elif tamper == 'event': p['market_event_supplement']['events'][0]['percent'] = '99'
    elif tamper == 'date': p['notices'][0]['ex_date'] = '2025-06-17'
    elif tamper == 'proof': p['notices'][0]['ex_date_source']['sha256'] = 'b'*64
    elif tamper == 'missing_ref': p['provenance'] = []
    elif tamper == 'linked': p['market_event_supplement']['linked_notice_ids'] = []
    elif tamper == 'unresolved': p['market_event_supplement']['unresolved_notice_ids'] = ['fake']
    elif tamper == 'conflicts': p['market_event_supplement']['conflicts'] = [{'notice_id': 'fake'}]
    elif tamper == 'policy': p['data_source_policy']['assignments'][1]['fields'] = ['basic_eps']
    if tamper:
        with pytest.raises(ValueError): validate_supplement(p, tmp_path)
    else:
        validate_supplement(p, tmp_path)












def test_fixed_source_conflict_keeps_both_observations_and_no_usable_date(tmp_path, monkeypatch):
    p = collected(tmp_path, monkeypatch)
    p['notices'][0]['vsdc_ex_date'] = '2025-06-19'
    apply_market_dates(p)
    assert p['notices'][0]['ex_date'] is None
    assert p['notices'][0]['vsdc_ex_date'] == '2025-06-19'
    assert 'ex_date_source' not in p['notices'][0]
    assert p['market_event_supplement']['conflicts'] == [
        {'notice_id': '1', 'official_date': '2025-06-19', 'cafef_date': '2025-06-18'}]


def test_unmatched_dates_are_counted_and_reapplying_is_idempotent():
    p = prepared()
    p['market_event_supplement']['requested_notice_ids'] = ['1', '2']
    p['notices'].append({**deepcopy(p['notices'][0]), 'notice_id': '2', 'total_dps_vnd': '1700'})
    apply_market_dates(p)
    assert p['market_event_supplement']['linked_notice_ids'] == ['1']
    assert p['market_event_supplement']['unresolved_notice_ids'] == ['2']
    first = deepcopy(p)
    apply_market_dates(p)
    assert p == first


def official_source(tmp_path):
    import hashlib
    raw = '''<h3 class="title-category">SYN: Trả cổ tức năm 2025 bằng tiền</h3>
        <div class="time-newstcph">01/06/2025</div><div class="content-category">
        <div class="row"><div class="item-info">Mã chứng khoán:</div><div class="item-info">SYN</div></div>
        <p>Mệnh giá: 10.000 đồng</p><p>Ngày đăng ký cuối cùng: 20/06/2025</p>
        <p>01 cổ phiếu được nhận 1.000 đồng</p><p>Ngày thanh toán: 15/07/2025</p>
        <p>Ngày giao dịch không hưởng quyền: 18/06/2025</p></div>'''.encode()
    sha = hashlib.sha256(raw).hexdigest()
    path = tmp_path/'data/raw/vsdc'/f'{sha}.html'
    path.parent.mkdir(parents=True); path.write_bytes(raw)
    return raw, {'url': 'https://vsdc.vn/vi/ad/1', 'sha256': sha, 'path': str(path.relative_to(tmp_path))}


def test_vsdc_cross_check_must_match_raw_and_stays_separate_from_cafef(tmp_path, monkeypatch):
    p = collected(tmp_path, monkeypatch)
    _, ref = official_source(tmp_path)
    p['provenance'].append(ref)
    p['notices'][0]['source'] = ref
    with pytest.raises(ValueError, match='đối chiếu VSDC'):
        validate_supplement(p, tmp_path)
    p['notices'][0]['vsdc_ex_date'] = '2025-06-18'
    validate_supplement(p, tmp_path)
    assert p['notices'][0]['ex_date_source']['provider'] == 'cafef'




def test_current_policy_uses_official_dates_without_cafef():
    from backend.dividends.sources import dividend_source_policy
    from backend.extraction.market_events import prepare_market_dates
    p = payload(); p['notices'][0]['ex_date'] = '2025-06-18'
    p['data_source_policy'] = dividend_source_policy()
    prepare_market_dates(p)
    assert p['notices'][0]['ex_date'] == '2025-06-18'
    assert all(g['provider'] != 'cafef' for g in p['data_source_policy']['assignments'])
    assert not p.get('market_event_supplement')
