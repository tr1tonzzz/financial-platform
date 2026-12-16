"""Điểm gọi các bước xử lý qua tiến trình riêng cho hai môi trường OCR tách biệt."""
import argparse
import json
from pathlib import Path
import sys
from .settings import load_settings


# Phân phối từng bước từ tham số CLI và chỉ nạp model hoặc mở database khi bước đó cần dùng.
def main():
    sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
    parser = argparse.ArgumentParser()
    parser.add_argument('stage', choices=['collect', 'collect-watch', 'collect-group', 'import-pdf', 'prepare-pdf', 'inspect-pdf', 'process-pdf', 'process-ssc', 'detect', 'recognize', 'store', 'migrate', 'collect-dividends', 'reparse-dividends', 'read-dividend-documents'])
    parser.add_argument('--config', '--profile', dest='profile', type=Path, required=True)
    parser.add_argument('--work-dir', type=Path)
    parser.add_argument('--pages', default='all')
    parser.add_argument('--dpi', type=int, default=180)
    parser.add_argument('--append', action='store_true')
    parser.add_argument('--cleanup', action='store_true')
    parser.add_argument('--ticker')
    parser.add_argument('--group', action='append', dest='groups')
    parser.add_argument('--collect-only', action='store_true')
    parser.add_argument('--year', type=int)
    parser.add_argument('--end-year', type=int)
    parser.add_argument('--as-of')
    parser.add_argument('--record-id')
    parser.add_argument('--period', default='annual')
    parser.add_argument('--scope', choices=['consolidated'], default='consolidated')
    parser.add_argument('--assurance', default='audited')
    parser.add_argument('--language', default='vi')
    parser.add_argument('--registry', type=Path)
    parser.add_argument('--pdf', type=Path)
    parser.add_argument('--legal-name')
    parser.add_argument('--collection-id', type=int)
    parser.add_argument('--document-id')
    parser.add_argument('--attachment-sha256')
    parser.add_argument('--financial-input', choices=['ssc','pdf','hybrid'])
    parser.add_argument('--include-policy-disclosures', action='store_true',
                        help='Tìm thêm nghị quyết/BCTN SSC cho xác nhận tổng năm; mặc định chỉ thu VSDC')
    args = parser.parse_args()
    if args.stage in ['collect', 'import-pdf'] and (args.ticker is None or (args.year is None and not (args.stage == 'collect' and args.record_id))):
        parser.error('Thu/nhập cần --ticker và --year')
    if args.stage == 'import-pdf' and args.pdf is None:
        parser.error('import-pdf cần --pdf')
    settings = load_settings(args.profile)
    from .api.auth import load_auth_environment
    load_auth_environment(settings.workspace)
    if args.stage == 'collect-group':
        from .collection.batch import collect_groups
        if not args.groups or args.year is None:
            parser.error('Thu nhóm cần --group và --year')
        registry = json.loads((args.registry or settings.source_registry).read_text(encoding='utf-8'))
        if args.financial_input is not None:
            registry['ssc'] = {**registry['ssc'], 'financial_input': args.financial_input}
        if registry['ssc'].get('financial_input') == 'pdf':
            parser.error('Thu nhóm dùng --financial-input ssc hoặc hybrid')
        result = collect_groups(settings, registry, args.groups, args.year, collect_only=args.collect_only)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if not result['completed']:
            raise SystemExit(1)
    elif args.stage == 'collect-watch':
        from .collection.rdp import collect_catalog
        from .storage.watchlist import require_company, store_observation
        from .storage.database import Database
        if not args.ticker:
            parser.error('Cập nhật theo dõi cần --ticker')
        ticker = args.ticker.strip().upper()
        registry = json.loads((args.registry or settings.source_registry).read_text(encoding='utf-8'))
        with Database.from_env_file(settings.database_env) as database:
            require_company(database.sessions, ticker)
            payload = collect_catalog(ticker, registry, settings.workspace)
            identifier = store_observation(database.sessions, settings.workspace, payload)
        print(json.dumps({'observation_id': identifier, 'ticker': ticker, 'status': payload['status'],
                          'records': len(payload['records']), 'errors': payload['errors']}))
    elif args.stage == 'process-ssc':
        from .pipeline import process_ssc
        print(json.dumps(process_ssc(args.work_dir, settings, cleanup=args.cleanup), ensure_ascii=False), flush=True)
    elif args.stage == 'process-pdf':
        from .pipeline import process_pdf
        print(json.dumps(process_pdf(args.work_dir, settings, args.profile), ensure_ascii=False), flush=True)
    elif args.stage == 'prepare-pdf':
        from .collection.pdf import prepare_ssc_pdf
        print(prepare_ssc_pdf(args.work_dir, settings), flush=True)
    elif args.stage == 'inspect-pdf':
        from .extraction.pdf_statements import inspect_pdf
        print(json.dumps(inspect_pdf(args.work_dir, settings), ensure_ascii=False), flush=True)
    elif args.stage in {'reparse-dividends', 'read-dividend-documents'}:
        from .storage.database import Database
        from .storage.dividends import reparse_collection
        if args.collection_id is None or args.collection_id <= 0:
            parser.error('Trích lại cổ tức cần --collection-id là số dương')
        with Database.from_env_file(settings.database_env) as database:
            ocr_pages = None
            if args.document_id or args.attachment_sha256:
                if args.stage != 'read-dividend-documents' or not (args.document_id and args.attachment_sha256):
                    parser.error('Đọc scan cần read-dividend-documents, --document-id và --attachment-sha256')
                from .storage.dividends import read_collection
                from .storage.models import DividendCollection
                from .collection.disclosure_evidence import recognize_disclosure
                with database.sessions() as db:
                    row = db.get(DividendCollection, args.collection_id)
                    if row is None:
                        raise LookupError('Không tìm thấy bộ nguồn cổ tức')
                    payload = read_collection(db, row.ticker, args.collection_id)['payload']
                ocr_pages = recognize_disclosure(payload, settings, args.profile, args.document_id, args.attachment_sha256, args.pages, args.dpi)
            identifier = reparse_collection(database.sessions, args.collection_id, settings.workspace,
                                           inspect_documents=args.stage == 'read-dividend-documents', ocr_pages=ocr_pages, settings=settings)
        print(json.dumps({'dividend_collection_id': identifier, 'parent_collection_id': args.collection_id,
                          'processing': 'reparse_verified_raw', 'review_status': 'pending_review'}))
    elif args.stage == 'collect-dividends':
        from .collection.vsdc import collect
        from .storage.dividends import store_collection
        from .storage.database import Database
        if args.ticker is None or args.year is None or args.end_year is None:
            parser.error('Thu cổ tức cần --ticker, --year và --end-year')
        registry = json.loads((args.registry or settings.source_registry).read_text(encoding='utf-8'))
        payload = collect(args.ticker.upper(), args.year, args.end_year, registry, settings.workspace, args.as_of)
        from .collection.disclosures import supplement_collection
        supplemental = supplement_collection(payload, registry, settings.workspace, enabled=args.include_policy_disclosures)
        from .dividends.sources import dividend_source_policy
        payload['data_source_policy'] = dividend_source_policy()
        with Database.from_env_file(settings.database_env) as database:
            identifier = store_collection(payload, settings.workspace, database.sessions)
        print(json.dumps({'dividend_collection_id': identifier, 'notices': len(payload['notices']), 'pages': payload['pages_visited'],
                          'rights_pages': (payload.get('rights_index') or {}).get('pages_visited'),
                          'rights_count': (payload.get('rights_index') or {}).get('record_count'),
                          'supplementary_documents': len(supplemental['documents']), 'supplementary_status': supplemental['status'],
                          'market_date_policy': 'official_sources_only'}))
    elif args.stage in ['collect', 'import-pdf']:
        from .collection import ReportTarget
        registry = json.loads((args.registry or settings.source_registry).read_text(encoding='utf-8'))
        if args.financial_input is not None:
            registry['ssc'] = {**registry['ssc'], 'financial_input': args.financial_input}
        if args.stage == 'collect' and args.record_id:
            from .collection.models import CompanyQuery
            target = CompanyQuery(args.ticker)
        else:
            target = ReportTarget(args.ticker, args.year, args.period, args.scope, args.assurance, args.language)
        if args.stage == 'collect':
            from .collection.rdp import collect_ssc
            work = collect_ssc(target, registry, settings.workspace, args.record_id)
        else:
            from .collection.pdf import ingest_pdf
            work = ingest_pdf(args.pdf, target, registry, settings.workspace, args.legal_name)
        print(work, flush=True)
    elif args.stage == 'detect':
        from .ocr.detection import detect_report
        detect_report(args.work_dir, settings, args.pages, args.dpi, args.append)
    elif args.stage == 'recognize':
        from .ocr.recognition import recognize_report
        recognize_report(args.work_dir, settings, args.pages)
    else:
        from .storage.database import Database
        with Database.from_env_file(settings.database_env) as database:
            if args.stage == 'migrate':
                from .storage.migrate import upgrade_schema
                upgrade_schema(database.engine)
            else:
                from .storage.service import store_report
                store_report(args.work_dir, settings, database.sessions, args.cleanup)


if __name__ == '__main__':
    from .collection.models import CollectionError
    try:
        main()
    except CollectionError as error:
        import traceback
        traceback.print_exc()
        # Worker đọc lỗi nghiệp vụ có cấu trúc; không cần đưa traceback hoặc URL phiên lên UI.
        print(json.dumps({'error_code': error.code, 'message': str(error)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)
