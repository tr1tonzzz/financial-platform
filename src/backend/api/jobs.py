"""Điều phối một tác vụ cục bộ tại một thời điểm; dùng lại các bước pipeline và lưu trạng thái do code sinh ra."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import subprocess
import re
from backend.collection.models import CompanyQuery, ReportTarget, MIN_DIVIDEND_YEAR, INCOMPLETE_SOURCE_STATUSES
from threading import Lock
from uuid import uuid4
from backend.process import module_command
from backend.storage.models import ExtractionRun

logger = logging.getLogger(__name__)

STAGE_MESSAGES = {
    'refresh-watch': 'Đang đọc các nhóm công bố SSC đã cấu hình.',
    'collect': 'Đang thu từ danh mục SSC.',
    'collect-dividends': 'Đang thu đợt quyền từ VSDC và chứng từ chính sách từ SSC RDP; không thu CafeF.',
    'normalize': 'Đang trích, chuẩn hóa, lưu và đọc lại PostgreSQL.',
    'process-pdf': 'Đang OCR mọi trang PDF (Paddle + VietOCR), rồi trích bảng và lưu PostgreSQL; có thể mất vài phút.',
}
# Lỗi chọn nguồn mà người dùng xử lý được (chọn lại tin, chờ danh mục); trả nguyên thông báo của collector.
SELECTION_ERRORS = frozenset({
    'ambiguous_report_versions', 'report_not_found', 'incomplete_catalog', 'unresolved_pagination',
    'catalog_changed', 'ssc_assurance_conflict', 'ssc_assurance_unverified', 'missing_pdf_attachment',
    'ambiguous_attachment', 'unreadable_pdf', 'pdf_source_mismatch'})


# Điều phối một tác vụ trong tiến trình API hiện tại, lưu trạng thái để giao diện theo dõi.
class JobRunner:
    def __init__(self, settings, profile, sessions):
        self.settings, self.profile, self.sessions = settings, Path(profile).resolve(), sessions
        self.root = settings.workspace / 'data/jobs'
        self.lock = Lock()
        self.active = None
        self.executor = ThreadPoolExecutor(max_workers=1)
        # Khi tiến trình khởi động lại, không coi tác vụ con bị gián đoạn là đã hoàn tất.
        if self.root.exists():
            for path in self.root.glob('*/status.json'):
                try:
                    data = self.get(path.parent.name)
                except (OSError, ValueError, LookupError):
                    continue  # history() báo trạng thái hỏng; không làm mất toàn bộ dịch vụ.
                if isinstance(data, dict) and data.get('status') == 'running':
                    self.save({**data, 'status': 'interrupted', 'message': 'Dịch vụ đã khởi động lại; cần chạy lại công việc.'})

    # Ghi status qua file tạm rồi replace để frontend không đọc một JSON đang ghi dở.
    def save(self, data):
        directory = self.root / data['id']
        directory.mkdir(parents=True, exist_ok=True)
        temporary = directory/'status.tmp'
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(directory/'status.json')

    # Chỉ nhận job ID đúng dạng trước khi ghép đường dẫn và đọc trạng thái đã lưu.
    def get(self, job_id):
        if len(job_id) != 32 or any(c not in '0123456789abcdef' for c in job_id):
            raise LookupError('Không tìm thấy công việc.')
        path = self.root/job_id/'status.json'
        if not path.exists():
            raise LookupError('Không tìm thấy công việc.')
        return json.loads(path.read_text(encoding='utf-8'))

    def history(self):
        """Đọc trạng thái đã ghi nguyên tử, kể cả lỗi trước khi có bản dữ liệu trong DB."""
        jobs, unreadable = [], 0
        for path in self.root.glob('*/status.json'):
            if not re.fullmatch(r'[a-f0-9]{32}', path.parent.name):
                continue
            try:
                if not path.resolve().is_relative_to(self.root.resolve()):
                    raise ValueError('Invalid job path')
                value = self.get(path.parent.name)
                if not isinstance(value, dict) or value.get('id') != path.parent.name:
                    raise ValueError('Invalid job status')
                # JSON đọc được vẫn có thể sai cấu trúc. Báo thiếu lịch sử thay
                # vì để một status hỏng làm sập toàn bộ hàng đợi đối chiếu.
                if (not isinstance(value.get('action'), str) or not isinstance(value.get('status'), str)
                        or value.get('status') not in {'running', 'completed', 'failed', 'interrupted'}):
                    raise ValueError('Invalid job action or state')
                for field in ('ticker', 'stage', 'message', 'started_at', 'record_id', 'as_of'):
                    if field in value and value[field] is not None and not isinstance(value[field], str):
                        raise ValueError('Invalid job text field')
                if 'started_at' in value and value['started_at'] is None:
                    raise ValueError('Invalid job timestamp')
                for field in ('year', 'end_year', 'run_id'):
                    if value.get(field) is not None and type(value[field]) is not int:
                        raise ValueError('Invalid job scope')
                if value.get('result') is not None and not isinstance(value['result'], dict):
                    raise ValueError('Invalid job result')
                for field in ('status', 'supplementary_status', 'supplementary_market_status'):
                    if field in (value.get('result') or {}) and not isinstance(value['result'][field], str):
                        raise ValueError('Invalid source state')
                jobs.append(value)
            except (OSError, ValueError):
                unreadable += 1
        return jobs, ([f'Không đọc được trạng thái của {unreadable} công việc; danh sách lỗi chưa đầy đủ.'] if unreadable else [])

    # Kiểm phạm vi/tác vụ và giữ khóa lúc đặt active để hai yêu cầu không tạo hai job cùng lúc.
    def start(self, action, ticker=None, year=None, run_id=None, record_id=None, end_year=None, as_of=None, *, pdf=None, legal_name=None,
              kind=None, published=None, target_notice_id=None):
        source = None
        if action == 'refresh-watch':
            from backend.storage.watchlist import require_company
            ticker = (ticker or '').strip().upper()
            require_company(self.sessions, ticker)
        elif action == 'collect-dividends':
            ticker = (ticker or '').strip().upper()
            CompanyQuery(ticker)
            if year is None or end_year is None or not MIN_DIVIDEND_YEAR <= year <= end_year <= datetime.now(timezone.utc).year:
                raise ValueError('Thu cổ tức cần giai đoạn năm hợp lệ')
            if as_of is not None:
                from datetime import date
                if date.fromisoformat(as_of) > date.today():
                    raise ValueError('Ngày chốt không được ở tương lai')
        elif action == 'import-dividend-pdf' and pdf is not None:
            from datetime import date
            CompanyQuery(ticker)
            if kind not in {'notice', 'resolution'} or not MIN_DIVIDEND_YEAR <= year <= date.today().year:
                raise ValueError('Loại chứng từ hoặc năm lợi nhuận không hợp lệ.')
            if not published or date.fromisoformat(published) > date.today():
                raise ValueError('Chọn ngày văn bản hợp lệ, không ở tương lai.')
        elif action == 'import-pdf' and pdf is not None:
            target = ReportTarget(ticker, year)
        elif action == 'collect':
            ticker = (ticker or '').strip().upper()
            if record_id is not None:
                CompanyQuery(ticker)
                if not re.fullmatch(r'(?:[a-f0-9]{64}|rdp-[1-9][0-9]{0,18})', record_id):
                    raise ValueError('Mã tin SSC không hợp lệ')
                year = None  # Năm sẽ được xác minh từ biểu mẫu của tin đã chọn.
            else:
                ReportTarget(ticker, year)
        elif action == 'normalize':
            with self.sessions() as db:
                run = db.get(ExtractionRun, run_id)
                if run is None:
                    raise LookupError('Không tìm thấy lượt xử lý.')
                if run.pipeline not in {'ssc_html_statements_v1', 'rdp_json_statements_v1'}:
                    raise ValueError('Chuẩn hóa lại trên web hiện hỗ trợ bảng SSC; PDF dùng pipeline OCR hiện có.')
                source = run.provenance['source']
                if source.get('scope', 'consolidated') != 'consolidated':
                    raise ValueError('Chỉ hỗ trợ chuẩn hóa BCTC hợp nhất.')
                ticker, year = source['ticker'], source['fiscal_year']
        else:
            raise ValueError('Không hỗ trợ công việc này.')
        with self.lock:
            if self.active:
                raise RuntimeError('Đang có công việc chạy. Chờ hoàn tất trước khi tạo lần mới.')
            if action == 'import-pdf':
                from backend.collection.pdf import ingest_pdf
                registry = json.loads(self.settings.source_registry.read_text(encoding='utf-8'))
                # Hold the job lock while ingesting so a duplicate upload cannot rewrite an active OCR workspace.
                source = ingest_pdf(pdf, target, registry, self.settings.workspace, legal_name)
            elif action == 'import-dividend-pdf':
                from backend.collection.dividend_pdf import receive_pdf
                source = receive_pdf(pdf, self.settings.workspace)
            job = {'id': uuid4().hex, 'action': action, 'ticker': ticker, 'year': year,
                   'run_id': run_id, 'record_id': record_id, 'end_year': end_year, 'as_of': as_of, 'status': 'running', 'stage': 'queued',
                   'started_at': datetime.now(timezone.utc).isoformat(), 'message': 'Đang chờ xử lý.'}
            if action == 'import-dividend-pdf':
                job.update(document_kind=kind, published=published, target_notice_id=target_notice_id)
            self.save(job)
            self.executor.submit(self.execute, job.copy(), source)
            self.active = job['id']
            return job

    # Thu mới hoặc lấy nguồn từ DB để chuẩn hóa lại, chạy CLI có timeout và luôn cập nhật trạng thái cuối.
    def execute(self, job, source):
        try:
            environment = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
            def stage(name, *arguments, failure=None):
                """Chạy một bước CLI; failure thay thông báo lỗi chung và tắt nhận diện lỗi chọn báo cáo."""
                job.update(stage=name, message=STAGE_MESSAGES.get(name, STAGE_MESSAGES['normalize']))
                self.save(job)
                # Gọi module và đối số đã xác định, không chạy lệnh shell do trình duyệt gửi lên.
                # Giới hạn thời gian chạy để giữ dữ liệu trước đó và báo rõ trạng thái thất bại.
                # Đọc output bằng UTF-8 cố định: mặc định của Windows không đọc đúng tiếng Việt.
                result = subprocess.run(module_command(self.settings.inference_python, 'backend.cli',
                    *arguments, '--config', self.profile), cwd=self.settings.workspace, env=environment,
                    capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=7200 if 'process-pdf' in arguments else 900)
                (self.root/job['id']/f'{name}.log').write_text(result.stdout+result.stderr, encoding='utf-8')
                if result.returncode and failure:
                    raise RuntimeError(failure)
                if result.returncode:
                    try:
                        failure_detail = json.loads(result.stderr.strip().splitlines()[-1])
                    except (ValueError, IndexError):
                        failure_detail = {}
                    if failure_detail.get('error_code') in SELECTION_ERRORS:
                        job['error_code'] = failure_detail['error_code']
                        raise RuntimeError('Không tự chọn được báo cáo: ' + failure_detail['message'])
                    raise RuntimeError(f'Bước {name} thất bại. Chi tiết trong log công việc.')
                return result.stdout
            if job['action'] == 'refresh-watch':
                result = stage('refresh-watch', 'collect-watch', '--ticker', job['ticker'])
                summary = json.loads(result.strip().splitlines()[-1])
                job.update(status='completed', stage='completed', result=summary,
                    message='Đã cập nhật danh mục SSC.' if summary['status'] == 'complete' else
                            'Lần đọc chưa đầy đủ. Giữ mốc công bố đủ gần nhất; xem lỗi nguồn trước khi thử lại.')
                return
            if job['action'] == 'collect-dividends':
                result = stage('collect-dividends', 'collect-dividends', '--ticker', job['ticker'],
                               '--year', str(job['year']), '--end-year', str(job['end_year']),
                               *(['--as-of', job['as_of']] if job.get('as_of') else []),
                               failure='Thu cổ tức thất bại. Xem log công việc; bộ nguồn trước được giữ nguyên.')
                summary = json.loads(result.strip().splitlines()[-1])
                message = ('Đã lưu nguồn VSDC; chứng từ SSC còn lỗi, cần xem chi tiết và thu lại. Chưa tự duyệt.'
                           if summary.get('supplementary_status') in INCOMPLETE_SOURCE_STATUSES else
                           'Đã lưu và đọc lại nguồn cổ tức và chứng từ SSC; chưa tự duyệt.')
                job.update(status='completed', stage='completed', message=message, result=summary)
                return
            if job['action'] == 'import-dividend-pdf':
                from backend.storage.dividends import import_dividend_pdf
                job.update(stage='read-pdf', message='Đang đọc PDF và đối chiếu chứng từ cổ tức.')
                self.save(job)
                try:
                    summary = import_dividend_pdf(self.settings, self.profile, self.sessions, source, job['ticker'],
                                                  job['year'], job['document_kind'], job['published'], job['target_notice_id'])
                except ValueError as exc:
                    raise RuntimeError(str(exc)) from exc
                job.update(status='completed', stage='completed', result=summary,
                           message='PDF đã có trong bộ nguồn.' if summary.get('duplicate') else 'Đã lưu chứng từ và các trường trích được để duyệt.')
                return
            if job['action'] == 'import-pdf':
                result = stage('process-pdf', 'process-pdf', '--work-dir', str(source))
                summary = json.loads(result.strip().splitlines()[-1])
                job.update(status='completed', stage='completed', result=summary,
                           message='Đã xử lý PDF và lưu kết quả để đối chiếu, chờ duyệt.')
                return
            if source is None:
                selection = ['--record-id', job['record_id']] if job.get('record_id') else ['--year', str(job['year'])]
                output = stage('collect', 'collect', '--financial-input', 'ssc', '--ticker', job['ticker'], *selection)
                work = Path(output.strip().splitlines()[-1])
                self.settings.processing_directory(work)
                collected = json.loads((work/'source.json').read_text(encoding='utf-8'))
                if (collected['ticker'] != job['ticker'] or collected['scope'] != 'consolidated'
                        or (job.get('year') is not None and collected['fiscal_year'] != job['year'])
                        or (job.get('record_id') and collected.get('selected_record_id') != job['record_id'])):
                    raise ValueError('Nguồn thu không khớp doanh nghiệp, năm hoặc phạm vi yêu cầu')
                job.update(year=collected['fiscal_year'], scope=collected['scope'])
                self.save(job)
            else:
                work = self.settings.workspace/'runtime/processing'/f'normalize-{job["id"]}'
                work.mkdir(parents=True)
                # Dùng lại thông tin truy vết trong database làm đầu vào, không tự điền kết quả tài chính.
                (work/'source.json').write_text(json.dumps(source, ensure_ascii=False), encoding='utf-8')
            # Tác vụ web luôn đọc bảng SSC. PDF đính kèm chỉ để đối chiếu;
            # không để cấu hình cũ kích hoạt OCR khi thu hoặc chuẩn hóa lại.
            result = stage('normalize', 'process-ssc', '--work-dir', str(work), '--cleanup')
            summary = json.loads(result.strip().splitlines()[-1])
            job.update(status='completed', stage='completed', message=('Đã lưu bảng RDP. Người điều hành cần đối chiếu PDF của công bố SSC và duyệt bộ dữ liệu.' if summary.get('context_status') == 'unverified_table_filing_link' else 'Đã lưu và đọc lại PostgreSQL. Số liệu vẫn cần duyệt.'), result=summary)
        except Exception as error:
            # Ghi traceback vào log dịch vụ; giao diện chỉ nhận thông báo ngắn, không lộ chi tiết nội bộ.
            logger.exception('Job %s (%s) failed', job['id'], job['action'])
            job.update(status='failed', message=str(error) if isinstance(error, RuntimeError) else 'Không hoàn tất công việc. Kiểm tra log và nguồn trước khi chạy lại.')
        finally:
            job['finished_at'] = datetime.now(timezone.utc).isoformat()
            self.save(job)
            with self.lock:
                self.active = None

    # Chờ worker kết thúc trước khi đóng để tránh bỏ dở tác vụ khi API dừng bình thường.
    def close(self):
        self.executor.shutdown(wait=True)
