"""Định nghĩa sáu chỉ tiêu nền dùng chung cho trình đọc và phân tích."""
DEFINITIONS = {
    'net_income_total': ('Lợi nhuận sau thuế', 'Lợi nhuận sau thuế toàn bộ doanh nghiệp hợp nhất; không thay bằng phần của cổ đông công ty mẹ.'),
    'cfo': ('Dòng tiền kinh doanh', 'Lưu chuyển tiền thuần từ hoạt động kinh doanh trong cả năm.'),
    'cash_equivalents': ('Tiền và tương đương tiền', 'Số dư tiền và các khoản tương đương tiền tại ngày cuối kỳ.'),
    'total_assets': ('Tổng tài sản', 'Tổng cộng tài sản tại ngày cuối kỳ.'),
    'total_liabilities': ('Nợ phải trả', 'Tổng nợ phải trả, bao gồm cả khoản không phải nợ vay.'),
    'total_equity': ('Vốn chủ sở hữu', 'Tổng vốn chủ sở hữu tại ngày cuối kỳ.'),
}

# Mã/nhãn nghiệp vụ dùng chung cho SSC, PDF và phép tính UC5.
OUTFLOWS = {
    'capex': {
        'code': '21', 'label': 'Chi mua sắm, xây dựng TSCĐ và tài sản dài hạn khác',
        'aliases': ('Tiền chi để mua sắm, xây dựng TSCĐ và các tài sản dài hạn khác',
                    'Tiền chi mua sắm, xây dựng TSCĐ và các tài sản dài hạn khác'),
        'pdf_aliases': ('Tiền chi mua sắm, xây dựng TSCĐ', 'Tiền chi để mua sắm, xây dựng TSCĐ',
                        'Tiền chi mua tài sản cố định', 'Tiền chi để mua tài sản cố định',
                        'Tiền chi mua sắm, xây dựng tài sản cố định'),
        'definition': 'Độ lớn tiền chi theo dòng 21; không trừ thu thanh lý, không dùng lưu chuyển đầu tư thuần.',
    },
    'distribution': {
        'code': '36', 'label': 'Cổ tức, lợi nhuận đã trả cho chủ sở hữu (khoản gộp)',
        'aliases': ('Cổ tức, lợi nhuận đã trả cho chủ sở hữu',),
        'pdf_aliases': ('Cổ tức, lợi nhuận đã trả', 'Tiền cổ tức, lợi nhuận đã trả', 'Tiền chi trả cổ tức', 'Tiền trả cổ tức'),
        'definition': 'Phân phối gộp thực chi trong kỳ hợp nhất; chưa tách cổ đông thường công ty mẹ và lợi ích không kiểm soát.',
    },
}
