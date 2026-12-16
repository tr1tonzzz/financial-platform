"""Lưu/đọc ledger cổ tức, kiểm nguồn và revision; quyết định duyệt không sửa raw HTML."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from .models import DividendCollection, DividendReview, DividendAnalysis
from .reviews import ReviewConflict
from backend.collection import dividend_pdf
from backend.dividends.review import review_suggestions, policy_document_candidate, basis_evidence_candidates, annual_total_candidates
from backend.dividends.events import review_plan, source_changes
from backend.dividends.review import validate_resolution


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def source_path(workspace, reference):
    """Chỉ phục vụ artefact trong hai adapter đã kết nối, kể cả qua symlink."""
    root = Path(workspace).resolve()
    path = (root/reference['path']).resolve()
    allowed = [root/'data/raw/vsdc', root/'data/raw/ssc/disclosures', root/'data/raw/cafef', root/'data/raw/rdp/disclosures', root/'data/raw/manual/dividends']
    if not any(path.is_relative_to(directory) for directory in allowed) or path.suffix not in {'.html', '.pdf', '.json'}:
        raise ValueError('Nguồn cổ tức nằm ngoài kho chứng từ cho phép')
    return path


def store_collection(payload, workspace, sessions):
    from .legacy_market_sources import validate_supplement
    manual = payload.get('acquisition_mode') == 'operator_pdf'
    automatic = payload
    if manual:
        # Validate inherited observations for their original date range and source contract.
        automatic = {**payload, **payload.get('catalog_observation', {}),
                     'data_source_policy': payload.get('automatic_source_policy'),
                     'notices': [n for n in payload['notices'] if n['source'].get('provider') != 'operator_pdf']}
        if any(n.get('ex_date') for n in payload['notices'] if n['source'].get('provider') == 'operator_pdf'):
            raise ValueError('PDF nhập tay không xác nhận ngày GDKHQ theo nguồn tự động')
    if (automatic.get('data_source_policy') or {}).get('mode') == 'official_sources':
        from backend.dividends.sources import dividend_source_policy
        if automatic['data_source_policy'] != dividend_source_policy() or payload.get('market_event_supplement'):
            raise ValueError('Bộ nguồn chính thức không nhận bổ sung CafeF')
        if any((n.get('ex_date_source') or {}).get('provider') == 'cafef' for n in payload['notices']):
            raise ValueError('Không gắn ngày CafeF vào bộ nguồn chính thức')
        from backend.collection.html import Document as HtmlDocument
        from backend.extraction.dividends import parse_notice
        for notice in automatic['notices']:
            if notice.get('ex_date'):
                reference = notice.get('source') or {}
                path = source_path(workspace, reference)
                if not path.is_relative_to((Path(workspace)/'data/raw/vsdc').resolve()):
                    raise ValueError('Ngày GDKHQ thiếu nguồn VSDC trực tiếp')
                if hashlib.sha256(path.read_bytes()).hexdigest() != reference.get('sha256'):
                    raise ValueError('Hash chứng từ ngày GDKHQ không khớp')
                parsed = parse_notice(HtmlDocument(path.read_bytes()).root, payload['ticker'])
                if parsed.get('ex_date') != notice['ex_date']:
                    raise ValueError('Ngày GDKHQ không khớp chứng từ VSDC; không tự suy ngày')
    else:
        validate_supplement(automatic, workspace)
    if manual:
        documents = payload.get('manual_documents') or []
        if not documents or payload.get('catalog_complete') is not False:
            raise ValueError('PDF nhập tay cần chứng từ và không xác nhận độ phủ danh mục')
        for entry in documents:
            ref = entry['source']
            if (ref not in payload['provenance'] or ref.get('provider') != 'operator_pdf'
                    or ref['path'] != f"data/raw/manual/dividends/{ref['sha256']}.pdf"):
                raise ValueError('Chứng từ nhập tay chưa liên kết với PDF gốc')
    elif not payload.get('catalog_complete') or payload['expected_pages'] != payload['pages_visited']:
        raise ValueError('Danh mục cổ tức chưa hoàn chỉnh')
    rights = payload.get('rights_index')
    if rights is not None and (rights.get('complete') is not True or rights.get('pages_visited', 0) <= 0
            or rights.get('pages_visited') != rights.get('expected_pages')
            or len(rights.get('records', [])) != rights.get('record_count')
            or len({r['notice_id'] for r in rights.get('records', [])}) != rights.get('record_count')):
        raise ValueError('Danh mục thực hiện quyền chưa hoàn chỉnh hoặc trùng thông báo')
    for ref in payload['provenance']:
        path = source_path(workspace, ref)
        if hashlib.sha256(path.read_bytes()).hexdigest() != ref['sha256']:
            raise ValueError('Nguồn cổ tức thiếu hoặc hash không khớp')
    # Hash file đúng chưa đủ: mỗi thông báo còn phải dẫn tới đúng bản HTML
    # của chính nó trong provenance, không gắn nhầm chứng từ của đợt khác.
    references = {(r['url'], r['sha256']) for r in payload['provenance']}
    identifiers = [n['notice_id'] for n in payload['notices']]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError('Bộ nguồn có định danh thông báo trùng')
    for notice in payload['notices']:
        source = notice.get('source') or {}
        if (source.get('url'), source.get('sha256')) not in references:
            raise ValueError('Thông báo chưa liên kết đúng chứng từ đã kiểm hash')
        if notice.get('ticker', payload['ticker']) != payload['ticker']:
            raise ValueError('Thông báo không thuộc doanh nghiệp của bộ nguồn')
    documents = (payload.get('supplementary_disclosures') or {}).get('documents', [])
    if len({d['document_id'] for d in documents}) != len(documents):
        raise ValueError('Chứng từ SSC bổ sung trùng định danh')
    for document in documents:
        if document['ticker'] != payload['ticker']:
            raise ValueError('Chứng từ SSC không thuộc doanh nghiệp của bộ nguồn')
        for ref in [document['source'], *document['attachments']]:
            if (ref['url'], ref['sha256']) not in references:
                raise ValueError('Chứng từ SSC chưa liên kết đúng nguồn được kiểm hash')
    fingerprint = digest(payload)
    with sessions.begin() as db:
        # Serialize the last-version check with other collectors for this issuer.
        db.execute(select(func.pg_advisory_xact_lock(23019, func.hashtext(payload['ticker']))))
        if manual:
            latest = db.scalar(select(DividendCollection.id).where(DividendCollection.ticker == payload['ticker'])
                               .order_by(DividendCollection.id.desc()).limit(1))
            if latest != payload.get('parent_collection_id'):
                raise ValueError('Bộ nguồn vừa thay đổi. Tải lại và nhập PDF vào phiên bản mới.')
        identifier = db.scalar(insert(DividendCollection).values(ticker=payload['ticker'], input_sha256=fingerprint,
                            payload=payload).on_conflict_do_nothing(index_elements=['input_sha256']).returning(DividendCollection.id))
        if identifier is None:
            identifier = db.scalar(select(DividendCollection.id).where(DividendCollection.input_sha256 == fingerprint))
    with sessions() as db:
        stored = db.get(DividendCollection, identifier)
        if stored.payload != payload:
            raise ValueError('Đọc lại ledger cổ tức không khớp')
    # Xuất đúng payload đã đọc lại, gồm mọi nguồn bổ sung. Bản JSON do
    # collector VSDC ghi trước đó không được coi là kết quả tích hợp cuối.
    from backend.artifacts import write_json
    write_json(Path(workspace)/'data/processed/dividends'/payload['ticker']/(fingerprint+'.json'), payload)
    return identifier


def serialize_review(row):
    return None if row is None else {k: getattr(row, k) for k in ['id', 'decision', 'reviewer', 'reason', 'resolution']} | {'created_at': row.created_at.isoformat()}


def reparse_vsdc_notices(payload, workspace):
    """Đọc lại VSDC trước khi bổ sung; parser mới có thể đã đọc được trường còn thiếu.

    Chỉ sửa bản payload được caller sao chép, không sửa bộ nguồn/duyệt cũ.
    Lỗi chứng từ chính thức dừng bước bổ sung thay vì chuyển sang CafeF.
    """
    from backend.collection.html import Document as HtmlDocument
    from backend.extraction import dividends as parser
    from backend.dividends.sources import dividend_source_policy
    for ref in payload['provenance']:
        if hashlib.sha256(source_path(workspace, ref).read_bytes()).hexdigest() != ref['sha256']:
            raise ValueError('Nguồn cổ tức thiếu hoặc hash không khớp; không trích lại')
    notices = []
    for old in payload['notices']:
        reference = next((ref for ref in payload['provenance'] if
                          ref['url'] == old['source']['url'] and ref['sha256'] == old['source']['sha256']), None)
        if reference is None:
            raise ValueError('Thông báo không liên kết nguồn đã kiểm hash')
        parsed = parser.parse_notice(HtmlDocument(source_path(workspace, reference).read_bytes()).root, payload['ticker'])
        notices.append({**parsed, 'notice_id': old['notice_id'], 'source': old['source']})
    payload['notices'] = notices
    if payload.get('rights_index'):
        payload['rights_index']['mismatches'] = parser.rights_index_differences(payload['rights_index'], notices)
    payload['source_capabilities'] = parser.SOURCE_CAPABILITIES
    payload['parser_sha256'] = parser.parser_fingerprint()
    payload.setdefault('data_source_policy', dividend_source_policy())
    from backend.extraction.market_events import prepare_market_dates
    prepare_market_dates(payload)


def reparse_collection(sessions, identifier, workspace, *, inspect_documents=False, ocr_pages=None, settings=None):
    """Trích lại raw đã kiểm hash, tạo phiên bản chờ duyệt và giữ thời điểm thu gốc.

    Không truy cập nguồn mới, không sửa payload/decision cũ và không gọi
    thời điểm trích lại là thời điểm thu. Chứng từ PDF chỉ được kiểm hash.
    """
    with sessions() as db:
        row = db.get(DividendCollection, identifier)
        if row is None:
            raise LookupError('Không tìm thấy bộ nguồn cần trích lại')
        payload, parent_sha = deepcopy(row.payload), row.input_sha256
    if payload.get('manual_documents'):
        raise ValueError('Phiên bản có PDF nhập tay; lệnh trích lại HTML chỉ dùng cho bộ nguồn tự động.')
    reparse_vsdc_notices(payload, workspace)
    if payload.get('market_event_supplement'):
        # Trích lại VSDC không đổi nguồn CafeF đã thu thành nguồn chính thức.
        # Ghép lại theo số/ngày mới, rồi kiểm raw trước khi lưu phiên bản mới.
        from backend.extraction.market_events import apply_market_dates
        apply_market_dates(payload)
    if inspect_documents:
        from backend.collection.disclosure_evidence import inspect_disclosures, retained_ocr_pages
        if settings is not None:
            ocr_pages = {**retained_ocr_pages(payload, settings, replaced=ocr_pages or {}), **(ocr_pages or {})}
        inspect_disclosures(payload, workspace, ocr_pages)
    payload['reprocessing'] = {'parent_collection_id': identifier, 'parent_sha256': parent_sha,
                               'reparsed_at': datetime.now(timezone.utc).isoformat(),
                               'method': 'reparse_verified_raw'}
    return store_collection(payload, workspace, sessions)


def import_dividend_pdf(settings, profile, sessions, ref, ticker, year, kind, published, target_id=None):
    """Thêm PDF vào bản sao bộ nguồn mới nhất của doanh nghiệp và lưu thành phiên bản mới chờ duyệt."""
    with sessions() as db:
        previous = db.scalar(select(DividendCollection).where(DividendCollection.ticker == ticker)
                             .order_by(DividendCollection.id.desc()).limit(1))
        parent_id = previous.id if previous else None
        # Sửa trên bản sao: phiên bản đã lưu và quyết định duyệt của nó giữ nguyên.
        payload = deepcopy(previous.payload) if previous else dividend_pdf.empty_collection(ticker, year)
    if dividend_pdf.manual_duplicate(payload, ref, year, kind, published, target_id):
        return {'dividend_collection_id': parent_id, 'duplicate': True}
    pages = dividend_pdf.read_pages(ref, ticker, settings, profile)
    dividend_pdf.attach_pdf(payload, parent_id, ref, pages, year, kind, published, target_id)
    return {'dividend_collection_id': store_collection(payload, settings.workspace, sessions)}


def link_reviewed_pdf(sessions, workspace, collection_id, sha, target_id):
    """Liên kết sau khi xem trang nguồn; giữ lịch sử và để phiên bản mới chờ duyệt."""
    with sessions() as db:
        row = db.get(DividendCollection, collection_id)
        if row is None:
            raise LookupError('Không tìm thấy bộ chứng từ.')
        payload = deepcopy(row.payload)
    return store_collection(dividend_pdf.link_pdf(payload, collection_id, sha, target_id), workspace, sessions)


def read_collection(db, ticker, identifier=None, *, years=None, prefer_approved=False):
    query = select(DividendCollection).where(DividendCollection.ticker == ticker)
    if identifier is not None:
        query = query.where(DividendCollection.id == identifier)
    ordering = []
    if identifier is None:
        if years:
            ordering.append(((DividendCollection.payload['start_year'].as_integer() <= min(years)) &
                             (DividendCollection.payload['end_year'].as_integer() >= max(years))).desc())
        if prefer_approved:
            decision = (select(DividendReview.decision).where(DividendReview.collection_id == DividendCollection.id)
                        .order_by(DividendReview.id.desc()).limit(1).scalar_subquery())
            ordering.append(func.coalesce(decision == 'approved', False).desc())
    row = db.scalar(query.order_by(*ordering, DividendCollection.id.desc()).limit(1))
    if row is None:
        return None
    review = db.scalar(select(DividendReview).where(DividendReview.collection_id == row.id).order_by(DividendReview.id.desc()).limit(1))
    ledger = {'id': row.id, 'sha256': row.input_sha256, 'payload': deepcopy(row.payload),
            'review': serialize_review(review), 'review_revision': review.id if review else 0,
            'review_suggestions': review_suggestions(row.payload)}
    # Bảng duyệt dùng cùng phép phân tích với màn hình UC5; không tính tổng
    # riêng ở trình duyệt hoặc ghi số tổng hợp vào bộ nguồn bất biến.
    from backend.dividends.history import analyze_history
    history = analyze_history(ledger, list(range(row.payload['start_year'], row.payload['end_year']+1)), 'preview')
    ledger['effective_notices'] = history['timeline']
    ledger['verified_revisions'] = history['automatic_revision_amendments']
    ledger['basis_evidence_candidates'] = basis_evidence_candidates(history['timeline'], ticker, row.payload['as_of'])
    ledger['review_plan'] = review_plan(row.payload, (review.resolution if review and review.decision == 'approved' else {}))
    ledger['annual_total_candidates'] = annual_total_candidates(row.payload, history['timeline'])
    from backend.extraction.dividend_policy import cash_plan_candidates, document_policy_candidates
    ledger['document_policy_candidates'] = document_policy_candidates(row.payload)
    ledger['cash_plan_candidates'] = cash_plan_candidates(row.payload)
    from backend.dividends.review import annual_policy_suggestions
    ledger['suggested_annual_cash_policies'] = annual_policy_suggestions(
        row.payload, notices=history['timeline'], document_candidates=ledger['document_policy_candidates'])
    ledger['policy_document_candidates'] = [d for d in (row.payload.get('supplementary_disclosures') or {}).get('documents', [])
                                            if policy_document_candidate(d)]
    ledger['review_summary'] = [
        {'year': y['year'], 'known_dps': y['known_dps'], 'coverage_confirmed': y['coverage_confirmed'],
         'no_cash_policy': y.get('no_cash_policy'),
         'annual_confirmation': y['annual_confirmation'], 'annual_coverage': y['annual_coverage'],
         'source_review_status': y['source_review_status'],
         'stock_dividends': y['stock_dividends'],
         'components': y['components'], 'unresolved_notices': y['unresolved_notices']}
        for y in history['years']]
    ledger['share_distribution_events'] = history['share_distribution_events']
    ledger['missing_share_distribution_extractions'] = history['missing_share_distribution_extractions']
    latest_decision = (select(DividendReview.decision).where(DividendReview.collection_id == DividendCollection.id)
                       .order_by(DividendReview.id.desc()).limit(1).scalar_subquery())
    previous = db.scalar(select(DividendCollection).where(
        DividendCollection.ticker == ticker, DividendCollection.id < row.id, latest_decision == 'approved',
        DividendCollection.payload['start_year'].as_integer() == row.payload['start_year'],
        DividendCollection.payload['end_year'].as_integer() == row.payload['end_year'])
        .order_by(DividendCollection.id.desc()).limit(1))
    if previous is not None:
        previous_review = db.scalar(select(DividendReview).where(DividendReview.collection_id == previous.id)
                                   .order_by(DividendReview.id.desc()).limit(1))
        ledger['source_changes'] = source_changes(row.payload, {'id': previous.id, 'payload': previous.payload,
                                                               'review': serialize_review(previous_review)})
    return ledger


def list_collections(db):
    """Liệt kê cả các quan sát cũ để người duyệt chọn đúng phiên bản, kể cả mã chưa có BCTC."""
    latest_decision = (select(DividendReview.decision)
                       .where(DividendReview.collection_id == DividendCollection.id)
                       .order_by(DividendReview.id.desc()).limit(1).scalar_subquery())
    rows = db.execute(select(DividendCollection, latest_decision.label('decision'))
                      .order_by(DividendCollection.id.desc())).all()
    return [{'id': row.id, 'ticker': row.ticker, 'start_year': row.payload['start_year'],
             'end_year': row.payload['end_year'], 'notice_count': len(row.payload['notices']),
             'created_at': row.created_at.isoformat(), 'review_status': decision or 'pending_review'}
            for row, decision in rows]


def review_collection(sessions, identifier, expected_revision, decision, reviewer, reason, resolution, review_scope='selected'):
    if decision not in {'approved', 'rejected'} or not reviewer.strip() or not reason.strip():
        raise ValueError('Duyệt ledger cần quyết định, người duyệt và lý do')
    if review_scope not in {'selected', 'all'} or (review_scope == 'all' and decision != 'approved'):
        raise ValueError('Phạm vi duyệt toàn bộ chỉ áp dụng cho quyết định duyệt')
    resolution = deepcopy(resolution)
    resolution['review_scope'] = review_scope
    with sessions.begin() as db:
        row = db.scalar(select(DividendCollection).where(DividendCollection.id == identifier).with_for_update())
        if row is None:
            raise LookupError('Không tìm thấy bộ nguồn cổ tức')
        latest = db.scalar(select(DividendReview).where(DividendReview.collection_id == identifier).order_by(DividendReview.id.desc()).limit(1))
        if expected_revision != (latest.id if latest else 0):
            raise ReviewConflict('Ledger đã có quyết định mới; tải lại trước khi duyệt')
        # Duyệt theo lô chỉ xác nhận số trích của các chứng từ hợp lệ.
        # Độ đầy đủ năm và khả năng tính tỷ số được kiểm độc lập bên dưới.
        resolution['workflow_version'] = 2
        if decision == 'rejected':
            resolution = {'workflow_version': 2, 'review_scope': 'selected', 'notice_ids': []}
        else:
            try:
                plan = review_plan(row.payload, resolution)
            except (AttributeError, KeyError, TypeError) as error:
                raise ValueError('Cấu trúc xác nhận sửa/hủy không hợp lệ') from error
            selected = resolution.get('notice_ids')
            if review_scope == 'all':
                if selected is not None and set(selected) != set(plan['notice_ids']):
                    raise ValueError('Danh sách duyệt đã khác kế hoạch; tải lại và kiểm các mục còn thiếu')
                selected = plan['notice_ids']
            elif selected is None:
                selected = plan['notice_ids']
            if not isinstance(selected, list) or not set(selected) <= set(plan['notice_ids']):
                raise ValueError('Có thông báo chưa đủ dữ liệu hoặc chưa xử lý sửa/hủy trong danh sách duyệt')
            resolution['notice_ids'] = sorted(selected)
            if not set(resolution.get('amendments', {})) <= set(selected):
                raise ValueError('Quan hệ sửa/hủy cần được duyệt cùng thông báo điều chỉnh trong lô')
            resolution['complete_years'] = sorted(int(y) for y in resolution.get('annual_cash_policies', {}))
            validate_resolution(row.payload, resolution)
            if not selected and not resolution['complete_years'] and not resolution.get('cash_plan_evidence'):
                duplicates = any('conflicting_cash_notices' in n['reasons'] for n in plan['excluded'])
                raise ValueError('Chưa có số trích đủ điều kiện duyệt: ' +
                                 ('thông báo trùng/mâu thuẫn cùng đợt' if duplicates else 'cổ tức chưa trích đủ dữ liệu'))
            from backend.dividends.history import analyze_history
            candidate = {'id': row.id, 'sha256': row.input_sha256, 'payload': row.payload,
                         'review': {'decision': 'approved', 'resolution': resolution}, 'review_revision': 0}
            history = analyze_history(candidate, list(range(row.payload['start_year'], row.payload['end_year']+1)), 'preview')
            # Chứng từ tổng năm hợp lệ có thể chưa khớp các đợt đã thu.
            # Giữ sai lệch để tra soát, không biến nó thành xác nhận đủ năm
            # và không chặn duyệt các số trích đã đối chiếu đúng nguồn.
            resolution['complete_years'] = [y['year'] for y in history['years'] if y['coverage_confirmed']]
        entry = DividendReview(collection_id=identifier, decision=decision, reviewer=reviewer.strip(),
                               reason=reason.strip(), resolution=resolution)
        db.add(entry)
        db.flush()
        return serialize_review(entry)


def save_analysis(sessions, payload, note, owner_username='__legacy__'):
    if len(note) > 5000 or payload.get('kind') != 'dividend' or not payload.get('snapshot_id'):
        raise ValueError('Bối cảnh lưu phân tích không hợp lệ')
    with sessions.begin() as db:
        row = DividendAnalysis(owner_username=owner_username.casefold(), snapshot_id=payload['snapshot_id'],
                               payload=payload, note=note)
        db.add(row)
        db.flush()
        return {'id': row.id, 'snapshot_id': row.snapshot_id}


def delete_analysis(sessions, analysis_id, expected_snapshot, owner_username='__legacy__'):
    """Xóa đúng snapshot đã chọn trong một transaction; không đụng bộ nguồn/duyệt.

    Khóa hàng để hai yêu cầu xóa đồng thời không cùng báo thành công.
    """
    with sessions.begin() as db:
        row = db.scalar(select(DividendAnalysis).where(
            DividendAnalysis.id == analysis_id,
            DividendAnalysis.owner_username == owner_username.casefold()
        ).with_for_update())
        if row is None:
            raise LookupError('Không tìm thấy lần phân tích cổ tức')
        if row.snapshot_id != expected_snapshot:
            raise ReviewConflict('Bản lưu không khớp với bản đã chọn; tải lại danh sách trước khi xóa')
        db.delete(row)
        return {'deleted_id': analysis_id}
