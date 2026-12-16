"""Kiểm đường tải PDF thật trong schema PostgreSQL tạm, không ghi số thử vào sổ đang dùng."""
from pathlib import Path
from types import SimpleNamespace
import time

from fastapi.testclient import TestClient
import pymupdf
import pytest

from backend.api.app import create_app
from backend.api.jobs import JobRunner
from backend.api.service import ReportReader
from backend.collection.dividend_pdf import read_pages, receive_pdf
from test_dividend_history import pg


def pdf_bytes(text):
    font = Path(__file__).resolve().parents[1]/'fixtures/fonts/BeVietnamPro-Regular.ttf'
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_font(fontname='Vietnamese', fontfile=str(font))
        page.insert_text((40, 60), text, fontname='Vietnamese', fontsize=10)
        return doc.tobytes()


def test_operator_dividend_pdfs_through_review_and_readback(pg, tmp_path):
    settings = SimpleNamespace(workspace=tmp_path)
    runner = JobRunner(settings, tmp_path/'config.json', pg)
    app = create_app(settings, ReportReader(pg, tmp_path))
    with TestClient(app) as client:
        client.app.state.jobs = runner

        def upload(text, kind='notice', target=None, published='2025-05-02'):
            params = {'ticker': 'SYN', 'year': 2025, 'filename': 'cổ tức.pdf', 'kind': kind, 'published': published}
            if target:
                params['target_notice_id'] = target
            result = client.post('/api/jobs/pdf', params=params, headers={'content-type': 'application/pdf'},
                                 content=text if isinstance(text, bytes) else pdf_bytes(text))
            assert result.status_code == 202, result.text
            for _ in range(200):
                job = client.get('/api/jobs/'+result.json()['id']).json()
                if job['status'] != 'running':
                    return job
                time.sleep(.02)
            pytest.fail('PDF job did not finish')

        def ledger(job):
            assert job['status'] == 'completed', job['message']
            response = client.get('/api/dividend-collections/'+str(job['result']['dividend_collection_id']))
            assert response.status_code == 200, response.text
            return response.json()['ledger']

        text = ('Thông báo trả cổ tức bằng tiền năm 2025\nMã chứng khoán: SYN\n'
                'Ngày đăng ký cuối cùng: 10/06/2025\nNgày thanh toán: 20/06/2025\n'
                'Tỷ lệ thực hiện: Mỗi cổ phiếu được nhận 1.000 đồng.')
        pdf = pdf_bytes(text)
        first = ledger(upload(pdf))
        n, = first['payload']['notices']
        assert n['total_dps_vnd'] == '1000' and n['record_date'] == '2025-06-10'
        assert not first['review'] and not first['payload']['catalog_complete']
        repeat = upload(pdf)
        assert repeat['result'] == {'duplicate': True, 'dividend_collection_id': first['id']}
        approved = client.post(f"/api/dividend-collections/{first['id']}/reviews", json={
            'reviewer': 'operator', 'expected_revision': 0, 'decision': 'approved',
            'reason': 'Đối chiếu PDF thử nghiệm', 'review_scope': 'selected',
            'resolution': {'notice_ids': [n['notice_id']]}})
        assert approved.status_code == 201, approved.text
        linked = ledger(upload(text+'\nPhụ lục đối chiếu.', target=n['notice_id']))
        assert linked['review'] is None and linked['id'] != first['id']
        assert len(linked['payload']['notices']) == 1
        assert len(linked['payload']['notices'][0]['supporting_pdfs']) == 1
        amendment = ledger(upload('Thông báo điều chỉnh lịch thanh toán cổ tức bằng tiền năm 2025\n'
                                  'Mã chứng khoán: SYN\nĐiều chỉnh lịch thanh toán theo thông báo gốc.\n'
                                  'Ngày thanh toán mới: 22/06/2025.', target=n['notice_id'], published='2025-05-05'))
        changed = amendment['payload']['notices'][-1]
        assert changed['kind'] == 'amendment' and changed['operator_target_id'] == n['notice_id']
        assert not changed['components']
        resolution = ledger(upload('NGHỊ QUYẾT\nHỘI ĐỒNG QUẢN TRỊ\nSố: 05/NQ\nMã chứng khoán: SYN\n'
                                   'Tổng mức cổ tức bằng tiền cả năm 2025 là 2.000 đồng/cổ phiếu.\n'
                                   'Kế hoạch cổ tức tiền mặt năm 2025: 1.500 đồng/cp.\n'
                                   'Thông qua phương án phân phối lợi nhuận.', 'resolution'))
        assert len(resolution['payload']['notices']) == 2
        assert resolution['document_policy_candidates'][0]['total_dps_vnd'] == '2000'
        doc = resolution['payload']['manual_documents'][-1]
        assert doc['document_number'] == '05/NQ' and doc['pages'][0]['method'] == 'pdf_text'
        proof = client.get(f"/api/dividend-collections/{resolution['id']}/sources/{doc['source']['sha256']}")
        assert proof.status_code == 200 and proof.content.startswith(b'%PDF-')
        cash_plan, = resolution['cash_plan_candidates']
        assert cash_plan['planned_dps'] == '1500' and cash_plan['page'] == 1
        selected_plan = {'2025': cash_plan['evidence_id']}
        approved_plan = client.post(f"/api/dividend-collections/{resolution['id']}/reviews", json={
            'reviewer': 'operator', 'expected_revision': 0, 'decision': 'approved',
            'reason': 'Đã đối chiếu trang 1 của nghị quyết thử nghiệm', 'review_scope': 'selected',
            'resolution': {'cash_plan_evidence': selected_plan, 'notice_ids': []}})
        assert approved_plan.status_code == 201, approved_plan.text
        reviewed = client.get(f"/api/dividend-collections/{resolution['id']}").json()['ledger']
        assert reviewed['review']['resolution']['cash_plan_evidence'] == selected_plan
        assert reviewed['review']['resolution']['complete_years'] == []
        assert upload(text.replace('SYN', 'XYZ'))['status'] == 'failed'
        assert client.get('/api/dividends/SYN').json()['ledger']['id'] == resolution['id']
        separate = ledger(upload(text+'\nBản chụp bổ sung của thông báo.'))
        attachment = separate['payload']['manual_documents'][-1]['source']
        link = client.post(f"/api/dividend-collections/{separate['id']}/pdf-link",
                           json={'sha256': attachment['sha256'], 'target_notice_id': n['notice_id']})
        assert link.status_code == 201, link.text
        current = client.get('/api/dividends/SYN').json()['ledger']
        assert current['id'] == link.json()['dividend_collection_id']
        assert len(current['payload']['notices']) == 2 and current['review'] is None
        assert client.post(f"/api/dividend-collections/{separate['id']}/pdf-link",
                           json={'sha256': attachment['sha256'], 'target_notice_id': n['notice_id']}).status_code == 409
        runner.close()


def test_scan_uses_selected_pdf_pages(tmp_path, monkeypatch):
    path = tmp_path/'scan.pdf'
    with pymupdf.open() as pdf:
        pdf.new_page()
        pdf.save(path)
    ref = receive_pdf(path, tmp_path)
    def ocr(settings, profile, source, ticker, identifier, pages):
        assert pages == '1' and identifier == source['sha256']
        return {(identifier, 1): {'text': 'Kết quả từ OCR giả lập', 'provenance': {'test': True}}}
    monkeypatch.setattr('backend.collection.dividend_pdf.recognize_pdf_pages', ocr)
    page, = read_pages(ref, 'SYN', SimpleNamespace(workspace=tmp_path), None)
    assert page['method'] == 'paddle_detection_vietocr' and page['provenance'] == {'test': True}


def test_resolution_metadata_does_not_use_cover_letter():
    from backend.collection.dividend_pdf import add_document
    pages = [{'page': 1, 'method': 'pdf_text', 'text': 'CÔNG BỐ THÔNG TIN\nSố: 99/CB\nNgày 15 tháng 11 năm 2025'},
             {'page': 2, 'method': 'pdf_text', 'text': 'NGHỊ QUYẾT\nHỘI ĐỒNG QUẢN TRỊ\nSố: 05/NQ\nNgày 14 tháng 11 năm 2025\nThông qua tạm ứng cổ tức đợt 1 năm 2025.'}]
    payload = {'ticker': 'SYN', 'notices': [], 'provenance': []}
    add_document(payload, {'sha256': 'a'*64, 'filename': 'fixture.pdf'}, pages, 'resolution', '2025-11-14')
    item, = payload['manual_documents']
    assert item['metadata_page'] == 2 and item['document_number'] == '05/NQ'
    assert item['document_date'] == '2025-11-14' and item['clauses'][0]['scope'] == 'installment'
    assert not payload['notices']


def test_duplicate_pdf_is_detected_before_reading_pages():
    from backend.collection.dividend_pdf import empty_collection, manual_duplicate
    ref = {'sha256': 'a' * 64}
    payload = empty_collection('SYN', 2025)
    assert manual_duplicate(payload, ref, 2025, 'notice', '2025-05-02', None) is False
    payload['manual_documents'] = [{'source': ref, 'kind': 'notice', 'published_date_declared': '2025-05-02',
                                    'target_notice_id': None, 'requested_year': 2025}]
    assert manual_duplicate(payload, ref, 2025, 'notice', '2025-05-02', None) is True
    with pytest.raises(ValueError, match='thông tin khác'):
        manual_duplicate(payload, ref, 2025, 'resolution', '2025-05-02', None)
    automatic = {**empty_collection('SYN', 2025), 'provenance': [{'sha256': 'b' * 64}]}
    with pytest.raises(ValueError, match='chứng từ của bộ nguồn'):
        manual_duplicate(automatic, {'sha256': 'b' * 64}, 2025, 'notice', '2025-05-02', None)
