"""Ca tổng hợp cho thanh khoản, nợ vay và khả năng trả lãi; số giả định, không là số doanh nghiệp thật."""
from decimal import Decimal

from backend.analytics import analyze_reports
from backend.financial_position import CODES, financial_position
from test_profitability import report as base_report, set_line

BALANCE = {'100': ('A- TÀI SẢN NGẮN HẠN', 'current'), '310': ('I. Nợ ngắn hạn', 'liabilities'),
           '320': ('10. Vay và nợ thuê tài chính ngắn hạn', 'short'),
           '338': ('8. Vay và nợ thuê tài chính dài hạn', 'long'), '110': ('Tiền và các khoản tương đương tiền', 'cash'),
           '120': ('II. Các khoản đầu tư tài chính ngắn hạn', 'investments')}
INCOME = {'23': ('- Trong đó: Chi phí lãi vay', 'interest'),
          '50': ('15. Tổng lợi nhuận kế toán trước thuế(50=30+40)', 'pbt')}


def report(*, current='600', liabilities='400', short='150', long='50', cash='80', investments='20', interest='20',
           pbt='130',
           skip=(), **kwargs):
    """Bản SSC có đủ các dòng A2; `skip` bỏ qua mã dòng để mô phỏng mẫu báo cáo thiếu dòng.

    Vốn chủ sở hữu của bản gốc là 500 (dòng 400).
    """
    values = dict(current=current, liabilities=liabilities, short=short, long=long, cash=cash, investments=investments,
                  interest=interest, pbt=pbt)
    r = base_report(**kwargs)
    for kind, lines in [('balance_sheet', BALANCE), ('income_statement', INCOME)]:
        for code, (label, key) in lines.items():
            if code not in skip:
                set_line(r, kind, code, label, values[key])
    return r


def test_liquidity_borrowings_and_interest_cover_from_statement_lines():
    cells = financial_position(report(), 'approved', 2025)
    assert list(cells) == CODES
    assert Decimal(cells['current_ratio']['value']) == Decimal('1.5')
    assert cells['total_borrowings']['value'] == '200'
    assert cells['total_borrowings']['operands'] == ['short_term_borrowings', 'long_term_borrowings']
    # 200 − 80 − 20 = 100.
    assert cells['net_debt']['value'] == '100'
    assert cells['net_debt']['formula'] == 'total_borrowings − cash_equivalents − short_term_investments'
    assert Decimal(cells['borrowings_to_equity']['value']) == Decimal('0.4')
    # EBIT = 130 + 20 = 150; 150 / 20 = 7,5 lần.
    assert Decimal(cells['interest_coverage']['value']) == Decimal('7.5')
    assert cells['interest_coverage']['review_status'] == 'approved'


def test_net_cash_keeps_negative_sign_and_zero_interest_is_explained():
    cells = financial_position(report(cash='500', interest='0'), 'approved', 2025)
    assert cells['net_debt']['value'] == '-320'
    assert cells['interest_coverage']['reason'] == 'no_interest_expense'


def test_missing_borrowing_line_blocks_totals_instead_of_counting_zero():
    cells = financial_position(report(skip=('338',)), 'approved', 2025)
    assert cells['total_borrowings']['reason'] == 'missing_financial_row'
    assert cells['net_debt']['value'] is None and cells['borrowings_to_equity']['value'] is None
    assert Decimal(cells['current_ratio']['value']) == Decimal('1.5')


def test_nonpositive_equity_blocks_leverage_ratio():
    r = report()
    set_line(r, 'balance_sheet', '400', 'D.VỐN CHỦ SỞ HỮU', '-10')
    assert financial_position(r, 'approved', 2025)['borrowings_to_equity']['reason'] == 'nonpositive_equity'


def test_unapproved_tables_only_show_in_preview():
    r = report(approved=False)
    assert financial_position(r, 'approved', 2025)['current_ratio']['reason'] == 'not_approved'
    assert financial_position(r, 'preview', 2025)['current_ratio']['status'] == 'preview'


def test_comparison_and_analysis_include_position_rows():
    output = analyze_reports([report(run=1, year=2024, short='100'), report(run=2)], 'approved')
    assert output['series'][0]['points'][1]['changes']['total_borrowings']['delta']['value'] == '50'
    comparison = analyze_reports([report(), report(ticker='BBB', run=2, current='800')], 'approved', 'comparison',
                                 baseline='AAA')
    item = comparison['comparisons'][0]['items']['current_ratio']
    assert Decimal(item['median']['value']) == Decimal('1.75')
