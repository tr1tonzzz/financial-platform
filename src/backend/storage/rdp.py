"""Verify raw RDP artefacts and persist unapproved snapshots with readback."""
import hashlib
import json
from pathlib import Path
import shutil
from backend.collection import rdp as collector
from backend.extraction import rdp as parser
from .repository import persist, read_statements
from .statements import read_verified


def store_rdp(work, source, settings, sessions, cleanup=False):
    root = settings.workspace
    if (source.get('acquisition_mode') != 'automatic_rdp_catalog' or not source.get('discovery', {}).get('complete')
            or source.get('collector_code_sha256') != hashlib.sha256(Path(collector.__file__).read_bytes()).hexdigest()):
        raise ValueError('Nguồn RDP thiếu độ phủ hoặc collector đã đổi; cần thu lại')
    payload = json.loads(read_verified(root/source['path'], root/'data/raw/rdp', source['sha256']))
    if any(payload[k] != source[k] for k in ('ticker', 'fiscal_year', 'scope', 'context')):
        raise ValueError('Ngữ cảnh RDP không khớp bản nguồn')
    record = payload.get('catalog_record') or {}
    disclosure_id = record.get('disclosureId')
    if type(disclosure_id) is not int or source.get('selected_record_id') != f'rdp-{disclosure_id}':
        raise ValueError('Bản nguồn RDP không khớp mã công bố đã chọn')
    if set(payload['tables']) != set(collector.TABLES) or not source.get('artifacts'):
        raise ValueError('Thiếu bộ bảng/bằng chứng RDP')
    for ref in source['artifacts']:
        read_verified(root/source['observation_path']/ref['path'], root/'data/raw/rdp', ref['sha256'])
    attachment = source.get('attachment')
    if attachment != payload.get('attachment'):
        raise ValueError('PDF đính kèm không khớp bộ nguồn RDP')
    if attachment:
        data = read_verified(root/attachment['path'], root/'data/raw/rdp/attachments', attachment['sha256'])
        if not data.startswith(b'%PDF-'):
            raise ValueError('Chứng từ đính kèm RDP không phải PDF')
    rows, tables, summary = parser.parse_tables(payload)
    if not tables:
        raise ValueError('RDP không có bảng dữ liệu')
    summary['parser_sha256'] = hashlib.sha256(Path(parser.__file__).read_bytes()).hexdigest()
    identifier, output = persist(source, rows, summary, sessions, statements=tables)
    if sorted(read_statements(identifier, sessions), key=lambda t:t['key']) != sorted(tables, key=lambda t:t['key']):
        raise ValueError('Đọc lại PostgreSQL không khớp bảng RDP')
    destination = root/'data/processed'/f'{source["ticker"]}-{source["fiscal_year"]}-rdp-{source["sha256"][:12]}'
    destination.mkdir(parents=True, exist_ok=True)
    for name, value in [('source', source), ('processing', summary), ('candidates', rows), ('statements', tables), ('database-readback', output)]:
        (destination/f'{name}.json').write_bytes(collector.encode(value))
    if cleanup:
        shutil.rmtree(settings.processing_directory(work))
    return identifier, destination
