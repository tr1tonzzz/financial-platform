"""Unit variants, unsafe fallbacks and monetary conversion through the parser."""
import pytest
from backend.extraction.normalization import monetary_unit, UNIT_MULTIPLIERS
from backend.extraction.parser import unit
from test_parser import entry, page


@pytest.mark.parametrize('label,canonical,factor', [
    ('Đơn vị tính: tỷ đồng', 'tỷ đồng', 1000000000),
    ('ĐVT: tỉ đồng', 'tỷ đồng', 1000000000),
    ('Đơn vị: TỶ VNĐ', 'tỷ đồng', 1000000000),
    ('nghìn VND', 'nghìn đồng', 1000),
    ('Đơn vị tính: ngàn đồng Việt Nam', 'nghìn đồng', 1000),
    ('Đơn vị tính: 1.000 VND', 'nghìn đồng', 1000),
    ('triệu VND', 'triệu đồng', 1000000),
    ('Đơn vị tính: triệu VNĐ', 'triệu đồng', 1000000),
    ('Đơn vị tiền tệ: VND', 'VND', 1),
    ('Đơn vị tính: đồng', 'VND', 1),
    ('Unit: VND million', 'triệu đồng', 1000000),
    ('Units: billion VND', 'tỷ đồng', 1000000000),
])
def test_variants_are_converted_with_exact_scale(label, canonical, factor):
    assert monetary_unit(label) == canonical
    p = page()
    p['entries'][3]['text'] = label
    assert unit(p)[0] == canonical and UNIT_MULTIPLIERS[canonical] == factor


@pytest.mark.parametrize('label', ['Đơn vị tính: trăm đồng', 'Đơn vị: nghìn USD', 'Đơn vị: tỷ EUR',
                                   'Đơn vị tính: nghìn triệu VND', 'Đơn vị: đồng/cổ phiếu', 'Đơn vị: VND và USD'])
def test_unknown_declared_units_never_fall_back_to_vnd(label):
    with pytest.raises(ValueError):
        monetary_unit(label)
    p = page()
    p['entries'][3]['text'] = label
    p['entries'].append(entry(15, 'VND', [800, 180, 900, 200]))
    assert unit(p) == (None, [])


def test_conflicting_or_split_scales_are_not_unscaled_vnd():
    p = page()
    p['entries'].append(entry(20, 'triệu VND', [100, 60, 300, 80]))
    assert unit(p) == (None, [])
    p['entries'][-1]['text'] = 'nghìn'
    assert unit(p) == (None, [])
