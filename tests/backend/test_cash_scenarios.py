"""Kịch bản dòng tiền F07.1 trên giả định tổng hợp; không đọc hay ghi dữ liệu nguồn."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.dividends.analysis import cash_scenarios


def scenario(label, cfo, capex='80', distribution='60'):
    return {'label': label, 'cfo': cfo, 'capex': capex, 'distribution': distribution}


def test_scenarios_reuse_the_cash_formulas_and_keep_each_assumption_separate():
    actual, higher = cash_scenarios([scenario('Thực tế', '120'), scenario('CFO 150', '150')])
    # Ví dụ của F07.1: giữ CAPEX 80 và chi 60, đổi CFO 120 → 150 thì số dư −20 → 10.
    assert actual['calculations']['cash_after_distribution']['value'] == '-20'
    assert higher['calculations']['cash_after_distribution']['value'] == '10'
    assert higher['calculations']['coverage']['value'].startswith('1.0714285714')
    assert higher['label'] == 'CFO 150'


def test_zero_outflows_keep_the_not_applicable_reasons():
    (result,) = cash_scenarios([scenario('Không chi', '50', '0', '0')])
    assert result['calculations']['coverage']['reason'] == 'zero_selected_outflows'
    assert result['calculations']['distribution_coverage']['reason'] == 'zero_distribution'
    assert result['calculations']['cash_after_distribution']['value'] == '50'


def test_api_validates_integer_vnd_inputs_and_scenario_count():
    with TestClient(create_app(SimpleNamespace(), SimpleNamespace())) as client:
        ok = client.post('/api/cash-scenarios', json={'scenarios': [scenario('A', '-5')]})
        assert ok.status_code == 200
        assert ok.json()['scenarios'][0]['calculations']['cash_after_capex']['value'] == '-85'
        for bad in [[scenario('A', '1.5')], [scenario('A', '1', capex='-1')], [scenario('', '1')],
                    [scenario(str(i), '1') for i in range(5)], []]:
            assert client.post('/api/cash-scenarios', json={'scenarios': bad}).status_code == 422
