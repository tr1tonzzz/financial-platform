"""Portable audit package assembled solely from a saved analysis snapshot."""
import csv
import io
import json
from zipfile import ZipFile, ZIP_DEFLATED


def audit_package(content):
    analysis = content['analysis']
    rows = io.StringIO(newline='')
    writer = csv.writer(rows)
    writer.writerow(['year', 'metric', 'value', 'status', 'reason', 'formula', 'snapshot_path'])
    sources = set()

    def visit(node, path, year=None):
        if isinstance(node, list):
            for i, item in enumerate(node):
                visit(item, f'{path}/{i}', year)
        elif isinstance(node, dict):
            year = node.get('year', year)
            if 'value' in node and 'status' in node:
                writer.writerow([year, path.rsplit('/', 1)[-1], node['value'], node['status'],
                                 node.get('reason'), node.get('formula'), path])
            if node.get('sha256') and (node.get('url') or node.get('path')):
                sources.add((node['sha256'], node.get('url') or '', node.get('path') or ''))
            for key, item in node.items():
                visit(item, f'{path}/{key}', year)

    visit(analysis, '/analysis')
    for point in analysis.get('points', []):
        if point.get('source_sha256'):
            ref = point.get('source') or {}
            sources.add((point['source_sha256'], ref.get('url') or '', ref.get('path') or ''))
    steps = io.StringIO(newline='')
    details = csv.writer(steps)
    details.writerow(['profit_year', 'step', 'operand_or_result', 'source_or_status'])
    for annual in (analysis.get('history') or {}).get('years', []):
        year = annual['year']
        for component in annual.get('components', []):
            details.writerow([year, 'Announced cash DPS installment', component['dps_vnd'],
                              (component.get('source') or {}).get('sha256')])
        for key in ('known_dps', 'reference_dps', 'basic_eps', 'payout_percent'):
            cell = annual.get(key) or {}
            details.writerow([year, key, cell.get('value'), cell.get('reason') or cell.get('status')])
        plan = annual.get('plan_comparison') or {}
        if plan:
            for key in ('planned_dps', 'announced_dps', 'difference', 'percent', 'as_of'):
                if key in plan:
                    details.writerow([year, key, plan.get(key), plan.get('reason') or plan.get('status')])
    archive = io.BytesIO()
    with ZipFile(archive, 'w', ZIP_DEFLATED) as bundle:
        bundle.writestr('analysis.json', json.dumps(content, ensure_ascii=False, indent=2))
        bundle.writestr('calculations.csv', rows.getvalue().encode('utf-8-sig'))
        bundle.writestr('dividend-steps.csv', steps.getvalue().encode('utf-8-sig'))
        bundle.writestr('sources.json', json.dumps([dict(sha256=h, url=u, path=p) for h,u,p in sorted(sources)],
                                                   ensure_ascii=False, indent=2))
    return archive.getvalue()
