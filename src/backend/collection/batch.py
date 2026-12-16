"""Thu từng doanh nghiệp trong nhóm, giữ thành công khi một nguồn khác bị lỗi."""
from datetime import datetime, timezone

from backend.artifacts import write_json
from backend.company_catalog import comparison_groups, selected_group
from backend.collection.models import ReportTarget
from backend.collection.rdp import collect_ssc
from backend.pipeline import process_ssc
from backend.storage.database import Database
from backend.storage.service import store_report


def collect_groups(settings, registry, identifiers, year, *, collect_only=False):
    if not identifiers:
        raise ValueError('Chọn ít nhất một nhóm so sánh')
    groups = [selected_group(comparison_groups(registry), identifier) for identifier in dict.fromkeys(identifiers)]
    tickers = list(dict.fromkeys(ticker for group in groups for ticker in group['tickers']))
    for ticker in tickers:
        ReportTarget(ticker, year)
    observation = {'groups': groups, 'fiscal_year': year,
                   'started_at': datetime.now(timezone.utc).isoformat(), 'results': [], 'completed': False}
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    destination = settings.workspace/'data/runs'/f'group-collection-{stamp}.json'
    write_json(destination, observation)
    try:
        for ticker in tickers:
            print(f'Thu báo cáo {ticker} {year}', flush=True)
            result = {'ticker': ticker, 'fiscal_year': year}
            try:
                work = collect_ssc(ReportTarget(ticker, year), registry, settings.workspace)
                result['work_dir'] = str(work)
                if collect_only:
                    result['status'] = 'collected_pending_processing'
                elif registry['ssc'].get('financial_input') == 'hybrid':
                    result.update(process_ssc(work, settings))
                    result['status'] = 'stored_pending_review'
                else:
                    if registry['ssc'].get('financial_input') == 'pdf':
                        raise ValueError('Thu nhóm cần nguồn SSC hoặc hybrid; PDF riêng dùng pipeline hiện có')
                    with Database.from_env_file(settings.database_env) as database:
                        identifier, output = store_report(work, settings, database.sessions)
                    result.update(status='stored_pending_review', database_run_id=identifier, output=str(output))
            except Exception as error:
                # Mỗi target là transaction/lượt xử lý độc lập. Không dọn
                # nguồn lỗi hay rollback kết quả đã commit của target trước.
                result.update(status='failed', reason=getattr(error, 'code', type(error).__name__))
            observation['results'].append(result)
            write_json(destination, observation)
        observation['completed'] = all(result['status'] != 'failed' for result in observation['results'])
    finally:
        observation['finished_at'] = datetime.now(timezone.utc).isoformat()
        write_json(destination, observation)
    return {**observation, 'observation_path': str(destination)}
