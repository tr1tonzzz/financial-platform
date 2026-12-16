"""Quy tắc xác thực nhóm tham khảo và tra nhóm được người dùng chọn."""
from copy import deepcopy
import re

from backend.collection.models import CompanyQuery


def comparison_groups(registry):
    groups = registry.get('comparison_groups', [])
    if not isinstance(groups, list):
        raise ValueError('Danh mục nhóm so sánh phải là danh sách')
    identifiers = set()
    for group in groups:
        if (not isinstance(group, dict) or set(group) != {'id', 'label', 'tickers', 'note'}
                or not isinstance(group['id'], str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,39}', group['id'])
                or group['id'] in identifiers or not isinstance(group['label'], str) or not 1 <= len(group['label'].strip()) <= 120
                or not isinstance(group['note'], str) or not 1 <= len(group['note'].strip()) <= 500
                or not isinstance(group['tickers'], list) or not 1 <= len(group['tickers']) <= 20):
            raise ValueError('Nhóm so sánh thiếu thông tin hoặc trùng định danh')
        if len(set(group['tickers'])) != len(group['tickers']):
            raise ValueError('Thành viên nhóm so sánh bị trùng')
        for ticker in group['tickers']:
            CompanyQuery(ticker)
            if ticker not in registry.get('sources', {}):
                raise ValueError('Thành viên nhóm so sánh chưa được đăng ký')
        identifiers.add(group['id'])
    return deepcopy(groups)


def selected_group(groups, identifier):
    group = next((g for g in groups if g['id'] == identifier), None)
    if group is None:
        raise ValueError('Nhóm so sánh chưa được đăng ký')
    return deepcopy(group)
