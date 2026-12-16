"""Kiểm hash bảng nguồn SSC, chuẩn hóa, lưu và đọc lại toàn bộ dòng qua PostgreSQL."""
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

from backend.extraction import statements as parser
from backend.extraction import normalization, parser as core_parser
from backend.storage import repository
from backend.runtime import runtime_packages
from .repository import persist, read_statements


# Chỉ đọc bằng chứng trong vùng raw và đúng hash đã ghi trước khi dùng nó để trích số.
def read_verified(path, root, digest):
    path = path.resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError('Bằng chứng SSC nằm ngoài thư mục dữ liệu đã cấu hình')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('Hash dữ liệu nguồn SSC không khớp')
    return data


# Kiểm độ phủ danh mục và hash bằng chứng, trích bộ bảng SSC rồi lưu và đọc lại cả bảng lẫn sáu chỉ tiêu.
def store_statements(work, source, settings, sessions, cleanup=False):
    workspace = settings.workspace
    coverage = source.get('discovery', {})
    if (source.get('acquisition_mode') != 'automatic_ssc_catalog' or not coverage.get('complete')
            or coverage.get('pages_visited') != coverage.get('expected_pages')
            or len(coverage.get('records', [])) != coverage.get('record_count')):
        raise ValueError('Danh mục SSC chưa đủ độ phủ')
    from backend.collection import ssc
    if source['collector_code_sha256'] != ssc.LEGACY_COLLECTOR_SHA256:
        raise ValueError('Phiên bản collector SSC lưu trữ không khớp nguồn')
    payload = json.loads(read_verified(workspace/source['path'], workspace/'data/raw', source['sha256']))
    if (payload['ticker'], payload['fiscal_year'], payload['scope']) != (
            source['ticker'], source['fiscal_year'], source['scope']) or not payload['context']['verified']:
        raise ValueError('Ngữ cảnh bộ bảng SSC không khớp')
    if set(payload['tables']) != set(ssc.TABS):
        raise ValueError('Thiếu bảng nguồn SSC; không lưu một phần thành bộ đầy đủ')
    observation = workspace/source['observation_path']
    for artifact in [*coverage['snapshots'], *source['artifacts']]:
        read_verified(observation/artifact['path'], workspace/'data/raw', artifact['sha256'])
    rows, statements, summary = parser.parse_statements(payload, source.get('default_monetary_unit', 'VND'))
    summary.update({'parser_sha256': hashlib.sha256(Path(parser.__file__).read_bytes()).hexdigest(),
                    'core_rules_sha256': hashlib.sha256(Path(core_parser.__file__).read_bytes()).hexdigest(),
                    'normalization_sha256': hashlib.sha256(Path(normalization.__file__).read_bytes()).hexdigest(),
                    'repository_sha256': hashlib.sha256(Path(repository.__file__).read_bytes()).hexdigest(),
                    'storage_code_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                    'runtime': runtime_packages(['sqlalchemy', 'psycopg']),
                    'checked_at': datetime.now(timezone.utc).isoformat()})
    source = {**source, 'context_status': 'verified_ssc_form'}
    run_id, output = persist(source, rows, summary, sessions, statements=statements)
    readback = read_statements(run_id, sessions)
    if sorted(readback, key=lambda s: s['key']) != sorted(statements, key=lambda s: s['key']):
        raise ValueError('Đọc lại bảng/dòng PostgreSQL không khớp nguồn đã lưu')
    destination = workspace/'data/processed'/f'{source["ticker"]}-{source["fiscal_year"]}-ssc-{source["sha256"][:12]}'
    destination.mkdir(parents=True, exist_ok=True)
    for name, value in [('source', source), ('processing', summary), ('candidates', rows), ('statements', readback)]:
        (destination/f'{name}.json').write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    with (destination/'database-readback.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(output[0]))
        writer.writeheader()
        writer.writerows(output)
    if cleanup:
        # Chỉ dọn vùng xử lý tạm sau khi commit và đọc lại cả bảng lẫn sáu ứng viên chính xác.
        settings.processing_directory(work)
        shutil.rmtree(work)
    print(json.dumps({'ticker': source['ticker'], 'source': 'ssc_html_tables', 'database_run_id': run_id,
                      'present': summary['present_count'], 'targets': 6,
                      'statement_counts': summary['statement_counts'], 'cash_flow_method': summary['cash_flow_method'],
                      'balance_checks': summary['balance_checks'], 'output': str(destination)}, ensure_ascii=False), flush=True)
    return run_id, destination
