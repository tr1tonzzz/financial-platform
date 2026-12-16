"""Trích quyền cổ phiếu theo đúng mục nguồn; không suy năm từ ngày đăng tin.

Tỷ lệ là số CP mới trên số CP đang sở hữu, không phải tiền mặt hoặc lợi
suất. Giữ cả biểu thức tỷ lệ và phần lẻ để đối chiếu; không mô phỏng tài khoản.
"""
from decimal import Decimal, localcontext
import re


def distribution_kind(text):
    if re.search(r'cổ tức[^;\n]*?(?:bằng\s+)?cổ phiếu|phát hành cổ phiếu[^;\n]*?(?:trả|chi trả) cổ tức', text, re.I):
        return 'stock_dividend'
    if re.search(r'tăng vốn[^;\n]*(?:chủ sở hữu|vốn chủ)|phát hành[^;\n]*(?:chủ sở hữu|vốn chủ)|cổ phiếu thưởng', text, re.I):
        return 'capitalization_issue'
    return None


def stock_sections(body, purpose):
    """Mục đánh số tách tỷ lệ tiền/quyền mua khỏi mục CP miễn phí.

    Thông báo hỗn hợp không có mục riêng chỉ được đọc biểu thức mô tả
    CP cũ/CP mới; không lấy phần trăm tiền mặt làm tỷ lệ cổ phiếu.
    """
    headers = list(re.finditer(r'(?im)^\s*\d+[.)]\s*(?:Trả|Chi trả|Phát hành|Nhận|Thực hiện|Tham dự|Tạm ứng|Lấy ý kiến)[^\n]*', body))
    if headers:
        return [(h.group().strip(), body[h.end():headers[i+1].start() if i+1 < len(headers) else len(body)],
                 not bool(re.search(r'bằng tiền|tiền mặt|quyền mua|ESOP|người lao động', h.group(), re.I)))
                for i, h in enumerate(headers) if distribution_kind(h.group())]
    clauses = re.split(r';|\s+và\s+(?=(?:trả|chi trả|phát hành|thực hiện|nhận)\b)', purpose, flags=re.I)
    scopes = [c.strip() for c in clauses if distribution_kind(c)]
    mixed = bool(re.search(r'bằng tiền|tiền mặt|quyền mua|ESOP|người lao động', purpose, re.I))
    return [(c, body, not mixed) for c in scopes]


def share_ratio(text, *, isolated_stock_scope=True):
    """Đối chiếu chéo các biểu thức trong cùng mục, không chọn số đầu tiên.

    So tỷ lệ bằng nhân chéo trước khi chia Decimal để không tạo xung đột
    giả do phân số vô hạn. Phần trăm chỉ đọc dòng tỷ lệ, không đọc ví dụ.
    """
    pairs, percents, evidence = [], [], []
    number = r'-?\d+(?:,\d+)?'
    for line in text.splitlines():
        label = re.search(r'(?:Tỷ|Tỉ) lệ (?:thực hiện|phát hành|trả cổ tức|cổ tức)', line, re.I)
        if label and isolated_stock_scope:
            if re.search(r'(?:sau khi|sau đợt|sau)\s+(?:phát hành|tăng vốn)', line, re.I):
                return None, 'unresolved_share_ratio'
            pairs.extend((Decimal(a.replace(',', '.')), Decimal(b.replace(',', '.')))
                         for a, b in re.findall(rf'({number})\s*:\s*({number})', line[label.end():]))
            percents.extend(Decimal(p.replace(',', '.')) for p in re.findall(r'(-?\d+(?:[.,]\d+)?)\s*%', line[label.end():]))
        described = re.findall(rf'(?:sở hữu|cứ|có)\s+({number})\s+cổ phiếu[^.\n]{{0,80}}?'
                               rf'(?:được\s+)?nhận(?:\s+thêm)?\s+({number})\s+cổ phiếu', line, re.I)
        pairs.extend((Decimal(a.replace(',', '.')), Decimal(b.replace(',', '.'))) for a, b in described)
        if label or described:
            evidence.append(line.strip())
    if not pairs and percents:
        pairs = [(Decimal(100), p) for p in percents]
    if not pairs:
        return None, 'unresolved_share_ratio'
    old, new = pairs[0]
    with localcontext() as precision:
        precision.prec = 128
        if any(a <= 0 or b <= 0 or len(str(a)) > 30 or len(str(b)) > 30 for a, b in pairs):
            return None, 'unresolved_share_ratio'
        if any(new*a != b*old for a, b in pairs) or any(new*100 != p*old for p in percents):
            return None, 'conflicting_share_distribution_ratio'
        precision.prec = 64
        return {'old_shares': str(old), 'additional_shares': str(new),
                'percent': str(new / old * 100), 'factor': str(1 + new / old),
                'source_texts': list(dict.fromkeys(evidence))}, None


def parse_share_distributions(body, purpose, kind):
    if kind not in {'free_share_issue', 'mixed', 'rights_issue'}:
        return {'schema_version': 1, 'items': []}
    scopes = stock_sections(body, purpose)
    items = []
    for heading, scope, allow_percent in scopes:
        nature = distribution_kind(heading)
        years = sorted({int(y) for y in re.findall(r'(?<!\d)(20\d{2})(?!\d)', heading)})
        ratio, error = share_ratio(scope, isolated_stock_scope=allow_percent)
        reasons = [error] if error else []
        if len(scopes) > 1 and not re.search(r'(?m)^\s*\d+[.)]', body):
            ratio = None
            reasons = ['unresolved_share_distribution_components']
        if nature == 'stock_dividend' and len(years) != 1:
            reasons.append('missing_stock_dividend_profit_year')
        terms = [line.strip() for line in scope.splitlines()
                 if re.search(r'làm tròn|cổ phiếu lẻ|phần lẻ', line, re.I)]
        items.append({'distribution_kind': nature,
                      'profit_year': years[0] if nature == 'stock_dividend' and len(years) == 1 else None,
                      'profit_year_candidates': years if nature == 'stock_dividend' else [],
                      'ratio': ratio, 'source_heading': heading,
                      'rounding_terms': list(dict.fromkeys(terms)),
                      'status': 'needs_resolution' if reasons else 'parsed', 'reasons': reasons})
    return {'schema_version': 1, 'items': items}
