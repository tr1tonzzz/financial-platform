"""Official SSC RDP policy documents; financial tables remain a separate JSON flow."""
from datetime import date, datetime, timezone
import hashlib
from pathlib import Path

from backend.artifacts import save_source
from .models import CollectionError, fold
from .rdp import RdpClient, API

SECTIONS = {'PERIODIC_OTHER': 'Định kỳ khác', 'ABNORMAL_24H': 'Bất thường 24h-khác'}


def catalog_record(row):
    """Adapt catalog fields for existing policy classification, never financial values."""
    date = row.get('approvalDate')
    try:
        published = datetime.strptime(date, '%Y-%m-%d').strftime('%d/%m/%Y') if date else ''
    except (ValueError, TypeError) as error:
        raise CollectionError('unresolved_disclosure_date', 'Ngày công bố RDP không xác định') from error
    return {'rdp_id': row['disclosureId'], 'cells': [str(row['disclosureId']), row.get('exchange') or '',
        row['ticker'], row.get('titleVn') or '', row.get('companyName') or '', row.get('summaryVn') or '', published, '']}


def collect_disclosures(ticker, start_year, as_of, registry, workspace, *, payload):
    from .disclosures import missing_policy_years, relevant_disclosure, disclosure_role
    from .disclosure_evidence import inspect_disclosures
    if (payload['ticker'], payload['start_year'], payload['as_of']) != (ticker, start_year, as_of):
        raise ValueError('Phạm vi chứng từ bổ sung không khớp bộ nguồn')
    requested = missing_policy_years(payload)
    documents, provenance, catalogs, errors = [], [], [], []
    remaining = requested
    result = {'provider': 'ssc_rdp', 'documents': documents, 'provenance': provenance,
              'catalogs': catalogs, 'errors': errors, 'status': 'not_needed'}
    if not requested:
        result['selection'] = {'method': 'missing_annual_policy', 'requested_years': [], 'remaining_years': []}
        return result
    if not registry.get('rdp'):
        result.update(status='not_configured',
                      selection={'method': 'missing_annual_policy', 'requested_years': requested,
                                 'remaining_years': requested})
        return result
    workspace = Path(workspace)
    root = workspace/'data/raw/rdp/disclosures'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    observed = root/f'{ticker}-{stamp}'
    retrieved = datetime.now(timezone.utc).isoformat()
    def persist(raw, suffix, url):
        digest = hashlib.sha256(raw).hexdigest()
        path = root/(digest+suffix)
        save_source(path, raw)
        ref = {'provider': 'ssc_rdp', 'url': url, 'sha256': digest, 'path': str(path.relative_to(workspace)),
               'retrieved_at': retrieved, 'media_type': 'application/pdf' if suffix == '.pdf' else 'application/json'}
        provenance.append(ref)
        return ref
    with RdpClient(registry['rdp'], observed) as client:
        candidates = {}
        for category, section in SECTIONS.items():
            begin = len(client.artifacts)
            try:
                records = client.disclosures(ticker, category)
                refs = [{**a, 'path': str((observed/a['path']).relative_to(workspace)),
                         'retrieved_at': retrieved, 'media_type': 'application/json', 'provider': 'ssc_rdp'}
                        for a in client.artifacts[begin:]]
                provenance.extend(refs)
                catalogs.append({'section': section, 'complete': True, 'record_count': len(records),
                    'pages_visited': len(refs), 'expected_pages': len(refs), 'source_references': refs})
                for row in records:
                    try:
                        record = catalog_record(row)
                        if disclosure_role(record) is None:
                            continue
                        if relevant_disclosure(record, start_year, as_of):
                            candidates.setdefault(row['disclosureId'], (section, record, None))
                    except CollectionError as error:
                        errors.append({'section': section, 'document_id': 'rdp-'+str(row['disclosureId']), 'reason': error.code})
                        if error.code != 'unresolved_disclosure_date':
                            continue
                        try:
                            submitted = date.fromisoformat(row.get('submissionDate') or '').isoformat()
                        except (TypeError, ValueError):
                            continue
                        # Submission bounds discovery only. It cannot establish when the market saw the document.
                        if f'{start_year}-01-01' <= submitted <= as_of:
                            undated = catalog_record({**row, 'approvalDate': None})
                            if disclosure_role(undated):
                                candidates.setdefault(row['disclosureId'], (section, undated, submitted))
            except (CollectionError, ValueError) as error:
                errors.append({'section': section, 'reason': getattr(error, 'code', type(error).__name__)})
        for role in ('annual_resolution', 'annual_report'):
            if role == 'annual_report' and not remaining:
                continue
            for identifier, (section, record, submitted) in candidates.items():
                if disclosure_role(record) != role:
                    continue
                entry = None
                try:
                    detail = client.get('/disclosures/'+str(identifier))
                    if detail.get('id') != identifier or fold(detail.get('companyNameVi', '')) != fold(record['cells'][4]):
                        raise CollectionError('rdp_context_mismatch', 'Chứng từ RDP không khớp doanh nghiệp')
                    ref = client.artifacts[-1]
                    source = persist((observed/ref['path']).read_bytes(), '.json', ref['url'])
                    entry = {'document_id': 'rdp-'+str(identifier), 'ticker': ticker, 'section': section,
                        'provider': 'ssc_rdp', 'report_type': record['cells'][3], 'title': record['cells'][5],
                        'published_date': datetime.strptime(record['cells'][6], '%d/%m/%Y').date().isoformat() if not submitted else None,
                        **({'submission_date': submitted, 'publication_date_status': 'unknown'} if submitted else {}),
                        'fields': [], 'source': source, 'attachments': [], 'policy_status': 'unverified',
                        'profit_years': [], 'errors': []}
                    documents.append(entry)
                    attachments = detail.get('attachments')
                    if not isinstance(attachments, list):
                        raise CollectionError('rdp_attachment_shape', 'Danh sách đính kèm RDP không hợp lệ')
                    for attachment in attachments:
                        if not isinstance(attachment, dict) or not isinstance(attachment.get('fileName'), str):
                            raise CollectionError('rdp_attachment_shape', 'Đính kèm RDP thiếu tên tệp')
                        if not attachment['fileName'].lower().endswith('.pdf'):
                            raise CollectionError('unsupported_attachment_format', 'Chứng từ chính sách chưa phải PDF được hỗ trợ')
                        fid = attachment.get('fileId')
                        if type(fid) is not int or fid <= 0:
                            raise CollectionError('rdp_attachment_shape', 'Đính kèm RDP thiếu định danh')
                        previous_limit = client.http.max_bytes
                        try:
                            client.http.max_bytes = registry['rdp'].get('max_attachment_bytes', 52_428_800)
                            raw, url = client.raw(API+'/disclosures/attachments/'+str(fid)+'/download', pdf=True)
                        finally:
                            client.http.max_bytes = previous_limit
                        if not raw.startswith(b'%PDF-'):
                            raise CollectionError('invalid_pdf', 'Chứng từ RDP không phải PDF')
                        entry['attachments'].append({**persist(raw, '.pdf', url), 'filename': attachment['fileName']})
                    if not entry['attachments']:
                        entry['policy_status'] = 'missing_attachment'
                    else:
                        entry['policy_status'] = 'unverified_publication_date' if submitted else 'manual_review_required'
                    if not entry['attachments']:
                        errors.append({'document_id': entry['document_id'], 'section': section, 'reason': 'missing_attachment'})
                except (CollectionError, ValueError) as error:
                    reason = getattr(error, 'code', type(error).__name__)
                    errors.append({'document_id': 'rdp-'+str(identifier), 'section': section, 'reason': reason})
                    if entry:
                        entry['policy_status'] = 'incomplete'
                        entry['errors'].append(reason)
            combined = {**payload, 'provenance': [*payload.get('provenance', []), *provenance],
                        'supplementary_disclosures': {'documents': documents}}
            inspect_disclosures(combined, workspace)
            result['disclosure_evidence'] = combined['disclosure_evidence']
            remaining = missing_policy_years(combined)
    result.update(status='incomplete' if errors else 'collected',
        selection={'method': 'missing_annual_policy', 'requested_years': requested, 'remaining_years': remaining},
        collector_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    return result
