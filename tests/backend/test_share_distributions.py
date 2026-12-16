"""Ca giả lập nguồn quyền cổ phiếu; không là số tham chiếu doanh nghiệp thật."""
from copy import deepcopy
from decimal import Decimal

import pytest

from backend.extraction.dividends import parse_notice_text
from backend.dividends.history import analyze_history
from backend.dividends.events import review_plan
from test_dividend_history import ledger, notice, pg, source_payload


def stock(title='Trả cổ tức năm 2024 bằng cổ phiếu', body='Tỷ lệ thực hiện: 20% (sở hữu 10 cổ phiếu được nhận 02 cổ phiếu mới)', identifier='stock'):
    text = 'Mệnh giá: 10.000 đồng\nNgày đăng ký cuối cùng: 27/06/2025\n'+body
    parsed = parse_notice_text(text, 'SYN', 'SYN: '+title, '2025-06-01', {'Mã chứng khoán': 'SYN'})
    return {**parsed, 'notice_id': identifier, 'source': {'url': 'https://example.invalid/'+identifier, 'sha256': 'a'*64}}


@pytest.mark.parametrize('expression, expected', [
    ('Tỷ lệ thực hiện: 20% (sở hữu 10 cổ phiếu được nhận 02 cổ phiếu mới)', '20'),
    ('Tỷ lệ thực hiện: 20:3 (sở hữu 20 cổ phiếu được nhận thêm 03 cổ phiếu mới)', '15'),
    ('Tỷ lệ thực hiện: 1,5%', '1.5'), ('Tỷ lệ thực hiện: 3:1', '33.33333333333333333333333333333333333333333333333333333333333333'),
])
def test_stock_percentage_and_old_new_expression_are_source_backed(expression, expected):
    n = stock(body=expression)
    item = n['share_distributions']['items'][0]
    assert item['distribution_kind'] == 'stock_dividend' and item['profit_year'] == 2024
    assert Decimal(item['ratio']['percent']) == Decimal(expected)
    assert item['ratio']['source_texts'] and not item['reasons']
    assert n['share_ratio'] is not None


def test_cash_and_capitalization_sections_do_not_exchange_years_or_percentages():
    n = stock('Trả cổ tức năm 2023 bằng tiền; Phát hành cổ phiếu để tăng vốn từ nguồn vốn chủ sở hữu',
              '1. Trả cổ tức năm 2023 bằng tiền:\nTỷ lệ thực hiện: 10% mệnh giá (01 cổ phiếu nhận 1.000 đồng)\n'
              'Ngày thanh toán: 01/07/2025\n2. Phát hành cổ phiếu để tăng vốn từ nguồn vốn chủ sở hữu:\n'
              'Tỷ lệ thực hiện: 20:3 (sở hữu 20 cổ phiếu được nhận thêm 03 cổ phiếu mới)')
    item = n['share_distributions']['items'][0]
    assert item['distribution_kind'] == 'capitalization_issue' and item['profit_year'] is None
    assert Decimal(item['ratio']['percent']) == 15
    assert n['components'][0]['profit_year'] == 2023 and n['components'][0]['dps_vnd'] == '1000'


def test_issuing_shares_to_pay_dividends_is_not_mistaken_for_paid_rights_or_capitalization():
    n = stock('Phát hành cổ phiếu để trả cổ tức năm 2024')
    assert n['kind'] == 'free_share_issue'
    assert n['share_distributions']['items'][0]['distribution_kind'] == 'stock_dividend'
    assert n['share_distributions']['items'][0]['profit_year'] == 2024
    n = stock('Trả cổ tức năm 2023 bằng tiền và phát hành cổ phiếu để trả cổ tức',
              '1. Trả cổ tức năm 2023 bằng tiền:\nTỷ lệ thực hiện: 10%/mệnh giá (01 cổ phiếu nhận 1.000 đồng)\n'
              '2. Phát hành cổ phiếu để trả cổ tức:\nTỷ lệ thực hiện: 5:1')
    assert n['share_distributions']['items'][0]['profit_year'] is None


def test_stock_and_paid_rights_in_separate_sections_preserve_their_own_ratios():
    n = stock('Trả cổ tức năm 2024 bằng cổ phiếu; Thực hiện quyền mua cổ phiếu',
              '1. Trả cổ tức năm 2024 bằng cổ phiếu:\nTỷ lệ thực hiện: 10:1\n'
              '2. Thực hiện quyền mua cổ phiếu:\nTỷ lệ thực hiện: 10:2\nGiá phát hành: 12.000 đồng')
    item = n['share_distributions']['items'][0]
    assert Decimal(item['ratio']['percent']) == 10
    assert n['share_ratio'] is None  # Không áp hệ số miễn phí cho quyền hỗn hợp.


@pytest.mark.parametrize('body', ['Tỷ lệ thực hiện: 20% (sở hữu 10 cổ phiếu được nhận 3 cổ phiếu mới)',
                                'Tỷ lệ thực hiện: 10:1\nTỷ lệ thực hiện: 10:2'])
def test_conflicting_ratios_block_the_stock_value_and_basis_chain(body):
    n = stock(body=body)
    assert n['share_ratio'] is None
    assert n['share_distributions']['items'][0]['reasons'] == ['conflicting_share_distribution_ratio']
    row = analyze_history(ledger([n], approved=True), [2024], 'preview')['years'][0]
    assert row['stock_dividends']['items'][0]['ratio_percent']['value'] is None


@pytest.mark.parametrize('title', ['Trả cổ tức bằng cổ phiếu', 'Trả cổ tức năm 2023 và năm 2024 bằng cổ phiếu', 'Trả cổ tức các năm 2023–2024 bằng cổ phiếu'])
def test_unknown_profit_year_keeps_a_visible_unassigned_event_without_using_publication_year(title):
    n = stock(title)
    history = analyze_history(ledger([n], approved=True), [2024, 2025], 'preview')
    item = history['share_distribution_events'][0]
    assert item['profit_year'] is None and item['ratio_percent']['value'] is not None
    assert all(not y['stock_dividends']['items'] for y in history['years'])
    assert 'missing_stock_dividend_profit_year' in item['reasons']


@pytest.mark.parametrize('mode, available', [('approved', False), ('preview', True)])
def test_pending_stock_never_inherits_approval_from_the_cash_installment(mode, available):
    n = stock()
    source = ledger([notice(), n], approved=True)
    source['review']['resolution']['notice_ids'] = ['1']
    original = deepcopy(source)
    row = analyze_history(source, [2024], mode)['years'][0]
    value = row['stock_dividends']['items'][0]['ratio_percent']
    assert (value['value'] is not None) is available
    assert row['known_dps']['value'] is None  # CP không biến thành tiền mặt.
    assert source == original


def test_multiple_stock_installments_are_not_added_or_compounded_into_an_annual_return():
    one, two = stock(), stock(identifier='second')
    two['record_date'] = '2025-09-01'
    row = analyze_history(ledger([one, two], approved=True), [2024], 'approved')['years'][0]
    assert len(row['stock_dividends']['items']) == 2
    assert row['stock_dividends']['annual_total_percent'] is None
    assert row['stock_dividends']['scope'] == 'observed_installments'
    assert row['payout_percent']['value'] is None


def test_duplicate_stock_notices_stay_conflicting_and_outside_bulk_approval():
    source = ledger([stock(), stock(identifier='duplicate')], approved=True)
    row = analyze_history(source, [2024], 'preview')['years'][0]
    assert all(i['ratio_percent']['reason'] == 'conflicting_share_distribution_notices' for i in row['stock_dividends']['items'])
    assert review_plan(source['payload'])['notice_ids'] == []


def test_old_approved_collection_requires_reparse_instead_of_new_approved_extraction():
    n = stock(); del n['share_distributions']
    original = deepcopy(n)
    history = analyze_history(ledger([n], approved=True), [2024], 'approved')
    assert history['years'][0]['stock_dividends']['reason'] == 'share_distribution_reparse_required'
    assert history['share_distribution_events'] == [] and n == original


@pytest.mark.parametrize('title, body', [
    ('Trả cổ tức năm 2024 bằng tiền và cổ phiếu', '1. Trả cổ tức năm 2024 bằng tiền và cổ phiếu:\nTỷ lệ thực hiện: 10% mệnh giá'),
    ('Trả cổ tức năm 2024 bằng cổ phiếu và quyền mua cổ phiếu', 'Tỷ lệ thực hiện: 10:2'),
    ('Trả cổ tức năm 2024 bằng cổ phiếu', 'Tỷ lệ thực hiện: -10%'),
    ('Trả cổ tức năm 2024 bằng cổ phiếu', 'Tỷ lệ thực hiện: -10:2'),
    ('Trả cổ tức năm 2024 bằng cổ phiếu', 'Tỷ lệ thực hiện: 20% số cổ phiếu sau phát hành'),
])
def test_ambiguous_scope_invalid_sign_or_post_issue_denominator_is_not_assumed(title, body):
    n = stock(title, body)
    assert all(i['ratio'] is None for i in n['share_distributions']['items'])


def test_rounding_terms_are_preserved_without_simulating_investor_holdings():
    n = stock(body='Tỷ lệ thực hiện: 20%\nSố cổ phiếu được làm tròn xuống. Phần lẻ sẽ bị hủy bỏ.')
    item = n['share_distributions']['items'][0]
    assert item['rounding_terms'] == ['Số cổ phiếu được làm tròn xuống. Phần lẻ sẽ bị hủy bỏ.']
    assert 'received_shares' not in item


def test_completion_notice_is_only_a_candidate_not_an_automatically_approved_link():
    n = stock()
    credit = {**notice('credit'), 'kind': 'share_credit', 'components': [], 'record_date': n['record_date'],
              'credit_date': '2025-08-01', 'trading_date': '2025-08-01'}
    history = analyze_history(ledger([n, credit], approved=True), [2024], 'approved')
    item = history['share_distribution_events'][0]
    assert item['credit_date'] is None and item['trading_date'] is None
    assert item['completion_status'] == 'candidate'
    assert item['completion_evidence'][0]['notice_id'] == 'credit'


def test_reparse_review_and_save_stock_distribution_without_overwriting_old_source(pg, tmp_path):
    import hashlib
    from fastapi.testclient import TestClient
    from backend.api.app import create_app
    from backend.api.service import ReportReader
    from backend.collection.html import Document
    from backend.extraction.dividends import parse_notice
    from backend.storage.dividends import store_collection, review_collection, read_collection, reparse_collection
    raw = '''<h3 class="title-category">SYN: Trả cổ tức năm 2024 bằng cổ phiếu</h3>
<div class="time-newstcph">01/06/2025</div><div class="content-category">
<div class="row"><div class="item-info">Mã chứng khoán:</div><div class="item-info">SYN</div></div>
<p>Ngày đăng ký cuối cùng: 27/06/2025</p><p>Tỷ lệ thực hiện: 10:2</p>
<p>Làm tròn xuống; phần cổ phiếu lẻ bị hủy bỏ.</p></div>'''.encode()
    digest = hashlib.sha256(raw).hexdigest()
    path = tmp_path/'data/raw/vsdc'/f'{digest}.html'; path.parent.mkdir(parents=True); path.write_bytes(raw)
    ref = {'url': 'https://example.invalid/stock', 'sha256': digest, 'path': str(path.relative_to(tmp_path))}
    parsed = parse_notice(Document(raw).root, 'SYN'); del parsed['share_distributions']
    payload = ledger([{**parsed, 'notice_id': 'stock', 'source': ref}])['payload']
    payload['provenance'] = [ref]
    first = store_collection(payload, tmp_path, pg)
    prior = review_collection(pg, first, 0, 'approved', 'Synthetic tester', 'Synthetic prior review', {}, review_scope='all')
    second = reparse_collection(pg, first, tmp_path)
    with pg() as db:
        old, new = read_collection(db, 'SYN', first), read_collection(db, 'SYN', second)
    assert old['payload'] == payload and old['review']['id'] == prior['id']
    assert new['review'] is None and new['source_changes']['changed_notice_ids'] == ['stock']
    assert analyze_history(new, [2024], 'approved')['years'][0]['stock_dividends']['items'][0]['ratio_percent']['value'] is None
    assert Decimal(analyze_history(new, [2024], 'preview')['years'][0]['stock_dividends']['items'][0]['ratio_percent']['value']) == 20
    review_collection(pg, second, 0, 'approved', 'Synthetic tester', 'Checked stock terms', {}, review_scope='all')
    with TestClient(create_app(None, ReportReader(pg, tmp_path))) as client:
        selection = {'kind': 'dividend', 'mode': 'approved', 'run_ids': [], 'dividend_collection_id': second, 'start_year': 2024, 'end_year': 2024}
        analysis = client.post('/api/analytics', json=selection).json()
        value = analysis['history']['years'][0]['stock_dividends']['items'][0]['ratio_percent']['value']
        assert Decimal(value) == 20
        response = client.post('/api/dividend-analyses', json={'selection': selection, 'expected_snapshot': analysis['snapshot_id']})
        assert response.status_code == 201, response.text
        replay = client.get(f"/api/dividend-analyses/{response.json()['id']}").json()
        assert replay['analysis'] == analysis
    assert path.read_bytes() == raw
