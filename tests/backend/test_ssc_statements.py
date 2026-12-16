"""Ca giả định cho bảng SSC; không là bộ số chuẩn tài chính của VNM/HPG."""
from copy import deepcopy
from decimal import Decimal

import pytest

from backend.collection.models import CollectionError
from backend.artifacts import save_source
from backend.collection.ssc import record_id
from backend.extraction.statements import number, parse_statements, line_unit_kind


def catalog(title='Báo cáo kiểm toán năm hợp nhất 2025', number='1'):
    return [number, 'HOSE', 'VNM', 'Báo cáo tài chính Hợp nhất - Năm', 'Tên giả định', title, '02/03/2026', '']


def fixture_payload(unit='VND', method='indirect'):
    def table(kind, rows):
        headers = ['Chỉ tiêu', 'Mã số', 'Thuyết minh'] + (
            ['Số cuối kỳ', 'Số đầu kỳ'] if kind == 'balance_sheet' else ['Kỳ này Năm nay', 'Kỳ này Năm trước'])
        return {'statement_type': kind, 'headers': headers,
                'rows': [{'position': i, 'code': code, 'label': label, 'note': '', 'cells': [value, '0']}
                         for i, (code, label, value) in enumerate(rows)]}
    return {'ticker': 'VNM', 'fiscal_year': 2025, 'scope': 'consolidated',
            'context': {'verified': True, 'cash_flow_method': method,
                        'fields': [{'label': 'Đơn vị tính', 'value': unit}] if unit else []},
            'tables': {
                'BCDKT': table('balance_sheet', [('110', 'Tiền và các khoản tương đương tiền', '0'),
                    ('270', 'Tổng cộng tài sản', '1,000'), ('300', 'Nợ phải trả', '300'),
                    ('400', 'Vốn chủ sở hữu', '700'), ('410', 'Vốn chủ sở hữu', '700'),
                    ('430', 'Nguồn kinh phí', '0'), ('', 'Dòng nhóm chưa ánh xạ', '')]),
                'KQKD': table('income_statement', [('60', 'Lợi nhuận sau thuế', '100'),
                                                  ('70', 'Lãi cơ bản trên cổ phiếu', '1.25')]),
                'LCTT-TT': table('cash_flow_direct', [('20', 'Lưu chuyển tiền thuần từ hoạt động kinh doanh', '0')]),
                'LCTT-GT': table('cash_flow_indirect', [('20', 'Lưu chuyển tiền thuần từ hoạt động kinh doanh', '-200')])}}


@pytest.mark.parametrize('label,expected', [
    ('17.1. Lợi nhuận dùng để tính lãi cơ bản trên cổ phiếu', 'unspecified'),
    ('Tổng điều chỉnh giảm lợi nhuận dùng để tính lãi cơ bản trên cổ phiếu', 'unspecified'),
    ('Số cổ phiếu phổ thông bình quân gia quyền dùng để tính lãi cơ bản trên cổ phiếu', 'shares'),
    ('Số lượng bình quân gia quyền của cổ phiếu phổ thông đang lưu hành', 'shares'),
    ('Lãi cơ bản trên cổ phiếu', 'per_share'),
    ('18.2 Lãi suy giảm trên mỗi cổ phiếu', 'per_share'),
    ('Lãi/(lỗ) cơ bản trên cổ phiếu', 'per_share'),
    ('Lỗ cơ bản trên một cổ phiếu', 'per_share'),
    ('EPS cơ bản', 'per_share'),
    ('Cổ tức, lợi nhuận đã trả cho chủ sở hữu', 'unspecified'),
])
def test_eps_labels_do_not_turn_money_or_quantities_into_per_share_values(label, expected):
    assert line_unit_kind(label) == expected


@pytest.mark.parametrize('raw,expected', [('0', '0'), ('', None), ('-', None), ('1,000.25', '1000.25'),
                                          ('(1,234)', '-1234'), ('12,34', None), ('1.234', '1.234')])
def test_decimal_and_blank_are_distinct(raw, expected):
    assert number(raw) == (Decimal(expected) if expected is not None else None)


@pytest.mark.parametrize('ticker', ['VNM', 'HPG', 'FPT', 'PNJ', 'BID', 'NEW1'])
@pytest.mark.parametrize('method', ['direct', 'indirect'])
def test_ssc_mapping_uses_source_context_not_company_identity(ticker, method):
    payload = fixture_payload(method=method)
    payload['ticker'] = ticker
    original = deepcopy(payload)
    rows, tables, summary = parse_statements(payload)
    assert summary['present_count'] == 6
    assert all(row['ticker'] == ticker for row in rows)
    expected = '0' if method == 'direct' else '-200'
    assert next(r for r in rows if r['metric_code'] == 'cfo')['value_vnd'] == expected
    assert len(tables) == 4 and payload == original


@pytest.mark.parametrize('value_columns', [1, 3, 6])
def test_variable_source_columns_are_preserved_without_guessing_unknown_periods(value_columns):
    payload = fixture_payload()
    for table in payload['tables'].values():
        first_label = table['headers'][3]
        table['headers'] = table['headers'][:3] + [first_label] + [f'Cột khác {i}' for i in range(value_columns-1)]
        for row in table['rows']:
            row['cells'] = row['cells'][:1] + ['987'] * (value_columns-1)
    rows, tables, summary = parse_statements(payload)
    assert summary['present_count'] == 6
    assert len(summary['balance_checks']) == 2 * value_columns
    for table in tables:
        assert len(table['columns']) == value_columns
        assert all(c['column_role'] is None and c['fiscal_year'] is None for c in table['columns'][1:])
        assert all(len(line['numeric_values']) == value_columns for line in table['lines'])
    assert next(r for r in rows if r['metric_code'] == 'total_assets')['value_vnd'] == '1000'


def test_full_rows_six_metrics_and_explicit_cash_flow_method():
    rows, statements, summary = parse_statements(fixture_payload(unit='triệu đồng'))
    by_code = {r['metric_code']: r for r in rows}
    assert by_code['cfo']['value_vnd'] == '-200000000'
    assert by_code['cash_equivalents']['value_vnd'] == '0'
    assert summary['present_count'] == 6
    assert all(r['status'] == 'pending_review' for r in rows)
    tables = {s['key']: s for s in statements}
    assert tables['LCTT-TT']['metadata']['applicable'] is False
    assert tables['BCDKT']['lines'][-1]['code'] == ''
    assert tables['BCDKT']['lines'][-1]['numeric_values'] == [None, '0']
    assert tables['KQKD']['lines'][1]['numeric_values'][0] == '1.25'
    assert tables['KQKD']['lines'][1]['unit_kind'] == 'per_share'
    assert by_code['total_assets']['as_of_date'] == '2025-12-31'
    assert tables['BCDKT']['columns'][1]['as_of_date'] == '2024-12-31'


def test_unknown_method_and_unverified_context_are_not_assumed():
    rows, _, summary = parse_statements(fixture_payload(unit=None, method=None))
    assert summary['present_count'] == 5
    assert next(r for r in rows if r['metric_code'] == 'cfo')['reason'] == 'missing_or_ambiguous_row'
    payload = fixture_payload()
    payload['context']['verified'] = False
    rows, _, _ = parse_statements(payload)
    assert all(r['reason'] == 'unverified_report_context' and r['value_vnd'] is None for r in rows)


def test_conflicting_columns_and_duplicate_rows_are_not_chosen_arbitrarily():
    payload = fixture_payload()
    income = payload['tables']['KQKD']
    income['headers'] += ['Lũy kế Năm nay', 'Lũy kế Năm trước']
    for row in income['rows']:
        row['cells'] += ['999', '0']
    rows, _, _ = parse_statements(payload)
    assert rows[0]['reason'] == 'conflicting_current_columns'
    payload = fixture_payload()
    duplicate = deepcopy(payload['tables']['BCDKT']['rows'][1])
    duplicate['position'] = len(payload['tables']['BCDKT']['rows'])
    payload['tables']['BCDKT']['rows'].append(duplicate)
    rows, _, _ = parse_statements(payload)
    assert next(r for r in rows if r['metric_code'] == 'total_assets')['reason'] == 'missing_or_ambiguous_row'


def test_large_monetary_value_does_not_round_at_decimal_default_precision():
    payload = fixture_payload()
    payload['tables']['KQKD']['rows'][0]['cells'][0] = '123456789012345678901234567890'
    rows, _, _ = parse_statements(payload)
    assert rows[0]['value_vnd'] == '123456789012345678901234567890'


@pytest.mark.parametrize('unit', [None, ''])
def test_ssc_defaults_to_vnd_without_pdf_and_preserves_per_share_values(unit):
    rows, statements, summary = parse_statements(fixture_payload(unit=unit))
    assert summary['present_count'] == 6
    assert next(r for r in rows if r['metric_code'] == 'total_assets')['value_vnd'] == '1000'
    assert next(r for r in rows if r['metric_code'] == 'cash_equivalents')['value_vnd'] == '0'
    assert all(r['evidence']['unit_evidence'] == {'unit': 'VND', 'method': 'ssc_source_convention'} for r in rows)
    eps = next(s for s in statements if s['key'] == 'KQKD')['lines'][1]
    assert eps['numeric_values'][0] == '1.25' and eps['unit_kind'] == 'per_share'


@pytest.mark.parametrize('fields', [
    [{'label': 'Đơn vị tính', 'value': 'USD'}],
    [{'label': 'Đơn vị tính', 'value': 'VND'}, {'label': 'Đơn vị tính', 'value': 'triệu đồng'}],
])
def test_explicit_unsupported_or_conflicting_units_do_not_fall_back_to_vnd(fields):
    payload = fixture_payload()
    payload['context']['fields'] = fields
    with pytest.raises(ValueError):
        parse_statements(payload)


def test_ssc_default_does_not_override_explicit_scale_or_accept_invalid_configuration():
    rows, _, _ = parse_statements(fixture_payload(unit='triệu đồng'))
    assert rows[0]['value_vnd'] == '100000000'
    assert rows[0]['evidence']['unit_evidence']['method'] == 'ssc_declared_unit'
    with pytest.raises(ValueError):
        parse_statements(fixture_payload(unit=None), default_monetary_unit='USD')


def test_refresh_does_not_overwrite_original_source_or_accept_corruption(tmp_path):
    path = tmp_path/'synthetic-source.json'
    save_source(path, b'synthetic source bytes')
    original_mtime = path.stat().st_mtime_ns
    save_source(path, b'synthetic source bytes')
    assert path.stat().st_mtime_ns == original_mtime
    with pytest.raises(CollectionError):
        save_source(path, b'different bytes')
    assert path.read_bytes() == b'synthetic source bytes'
    assert not list(tmp_path.glob('*.part'))


def test_record_id_ignores_row_position_but_changes_with_summary():
    record = {'page': 1, 'cells': catalog()}
    reordered = deepcopy(record)
    reordered['page'] = 9
    reordered['cells'][0] = '999'
    assert record_id(reordered) == record_id(record)
    reordered['cells'][5] += ' (đính chính)'
    assert record_id(reordered) != record_id(record)


@pytest.mark.parametrize('label', [
    'chưa kiểm toán', 'Chưa được kiểm toán', 'chưa qua kiểm toán', 'không kiểm toán',
    'chưa được soát xét', 'unaudited', 'non-audited', 'not audited', 'not yet audited',
])
def test_negative_assurance_cannot_be_accepted_as_audited(label):
    from backend.collection.models import assurance
    assert assurance(label) == 'unreviewed'
