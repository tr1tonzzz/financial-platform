"""Render mô hình UML hiện hành, sinh ERD từ ORM và tạo mục lục có nguồn kiểm chứng.

Các sơ đồ hành vi là mã PlantUML được đối chiếu với implementation. ERD,
hash/line code, dữ liệu kiểm chứng và mọi SVG/HTML/ZIP đều do lệnh này sinh.
Không sửa file Astah đang mở hoặc ghi số thực nghiệm bằng tay.
"""
import argparse
import ast
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

from backend.storage.models import Base
from sqlalchemy.dialects import postgresql
from sqlalchemy import UniqueConstraint

ROOT = Path(__file__).resolve().parents[1]
DIAGRAMS = [
    ('use-cases', 'Use Case tổng thể', 'Sáu mục tiêu nghiệp vụ và các tác nhân ngoài biên hệ thống.',
     [('docs/research-platform/reports/bao-cao-03.md', None)]),
    ('company-activity', 'Activity luồng doanh nghiệp', 'Phân vai, quyết định và các nhánh chờ đối chiếu / bị từ chối.',
     [('src/backend/collection/ssc.py', 'collect_ssc'), ('src/backend/storage/reviews.py', 'approve_report')]),
    ('collection-review-sequence', 'Sequence thu thập và duyệt', 'Tác vụ nền, tiến trình CLI, nguồn SSC, transaction và xung đột revision.',
     [('src/backend/api/jobs.py', 'JobRunner'), ('src/backend/pipeline.py', 'process_ssc'), ('src/backend/storage/reviews.py', 'approve_report')]),
    ('analysis-sequence', 'Sequence khai thác và phân tích', 'Đọc cùng snapshot, điều kiện tính, lưu / mở lại và nhánh HTTP 409.',
     [('src/backend/api/service.py', 'ReportReader'), ('src/backend/dividends/analysis.py', 'analyze_dividends'), ('src/backend/storage/dividends.py', 'save_analysis')]),
    ('watchlist-sequence', 'Sequence UC6 theo dõi doanh nghiệp', 'Cập nhật theo yêu cầu, mốc đủ, lịch có nguồn và mở đúng bản sang UC3.',
     [('src/backend/collection/watchlist.py', 'collect_catalog'), ('src/backend/storage/watchlist.py', 'workspace'), ('src/backend/watchlist.py', 'compare_versions')]),
    ('data-model', 'ERD vật lý từ SQLAlchemy ORM', 'Bảng, kiểu cột, PK/FK và quan hệ thật; không biến JSONB thành bảng chưa tồn tại.',
     [('src/backend/storage/models.py', 'Base')]),
    ('components', 'Component các thành phần triển khai', 'React, API, lớp đọc/nghiệp vụ, hàng đợi, CLI, adapters và kho dữ liệu.',
     [('src/frontend/src/App.tsx', None), ('src/backend/api/app.py', 'create_app'), ('src/backend/process.py', 'module_command')]),
    ('deployment', 'Deployment môi trường đã chạy', 'Cấu hình localhost thực tế; không coi sơ đồ này là triển khai production.',
     [('config/pipeline.json', None), ('src/backend/api/app.py', 'main'), ('src/frontend/vite.config.ts', None)]),
]


def code_reference(relative, symbol):
    path = ROOT/relative
    raw = path.read_bytes()
    line = 1
    if symbol:
        tree = ast.parse(raw.decode('utf-8'))
        member = next((n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == symbol), None)
        if member is None:
            raise ValueError(f'Không còn symbol {symbol} trong {relative}')
        line = member.lineno
    return {'path': relative, 'symbol': symbol, 'line': line, 'sha256': hashlib.sha256(raw).hexdigest()}


def generate_erd(path):
    lines = ['@startuml', '!pragma layout smetana', 'skinparam defaultFontName Arial',
             'skinparam defaultFontSize 12', 'skinparam shadowing false',
             'title ERD vật lý - Sinh từ SQLAlchemy Base.metadata', 'hide circle']
    tables = sorted(Base.metadata.tables.values(), key=lambda t: t.name)
    groups = {'BCTC và quyết định duyệt': [], 'Cổ tức và lần phân tích': [], 'Theo dõi doanh nghiệp': []}
    for table in tables:
        group = 'Cổ tức và lần phân tích' if table.name.startswith('dividend_') else (
            'Theo dõi doanh nghiệp' if table.name in {'watched_companies', 'disclosure_observations'} else 'BCTC và quyết định duyệt')
        groups[group].append(table)
    for label, members in groups.items():
        lines.append(f'package "{label}" {{')
        for table in members:
            lines.append(f'entity "{table.name}" as T_{table.name} {{')
            for column in table.columns:
                keys = (' PK' if column.primary_key else '') + (' FK' if column.foreign_keys else '')
                markers = f' <<{keys.strip()}>>' if keys else ''
                typename = str(column.type.compile(dialect=postgresql.dialect()))
                lines.append(f'  {"* " if not column.nullable else "  "}{column.name} : {typename}{markers}')
            uniques = sorted({tuple(c.name for c in constraint.columns) for constraint in table.constraints
                              if isinstance(constraint, UniqueConstraint)})
            if uniques:
                lines.extend(['  --', '  Ràng buộc UNIQUE'])
                lines.extend('  ('+', '.join(columns)+')' for columns in uniques)
            lines.append('}')
        lines.append('}')
    for table in tables:
        for fk in sorted(table.foreign_keys, key=lambda f: f.parent.name):
            parent = fk.column.table.name
            lines.append(f'T_{parent} ||--o{{ T_{table.name} : {fk.parent.name}')
    lines.extend(['note bottom of T_dividend_analyses',
        'Payload giữ selection / IDs / kết quả trong JSONB.',
        'Không có FK từ JSONB đến từng nguồn báo cáo.', 'end note',
        'note bottom of T_disclosure_observations',
        'ticker ghép theo nghiệp vụ, không có FK tới watched_companies.',
        'Bỏ theo dõi vẫn giữ lịch sử quan sát.', 'end note',
        'legend bottom', '* : NOT NULL. PK/FK: khóa khai báo trong ORM.',
        'Một bản cha có 0..n bản con; mỗi FK hiện hành ở bản con là bắt buộc.',
        'Các bảng sự kiện cổ phiếu / thông báo chưa tách riêng: nội dung nằm trong JSONB.',
        'endlegend', '@enduml'])
    path.write_text('\n'.join(lines)+'\n', encoding='utf-8')
    return {'tables': len(tables), 'foreign_keys': sum(len(t.foreign_keys) for t in tables)}


def _render_bundle(source, output, jar, verification):
    source, output, jar = Path(source).resolve(), Path(output).resolve(), Path(jar).resolve()
    actual = json.loads(Path(verification).read_text(encoding='utf-8'))
    if actual.get('workflow_checks') != 'passed':
        raise ValueError('Bộ kiểm chứng chưa chạy thành công; không gắn nhãn đã kiểm tra cho diagram')
    output.mkdir(parents=True, exist_ok=True)
    schema = generate_erd(source/'data-model.puml')
    entries = []
    for stem, title, purpose, references in DIAGRAMS:
        path = source/(stem+'.puml')
        if not path.is_file():
            raise FileNotFoundError(path)
        refs = [code_reference(*ref) for ref in references]
        result = subprocess.run(['java', '-Djava.awt.headless=true', '-DPLANTUML_LIMIT_SIZE=8192', '-jar', str(jar),
            '-charset', 'UTF-8', '-tsvg', '-nometadata', '-failfast2', '-o', str(output), str(path)],
            capture_output=True, text=True, timeout=90)
        target = output/(stem+'.svg')
        if result.returncode or not target.is_file() or 'Syntax Error' in target.read_text(encoding='utf-8'):
            raise RuntimeError(f'Không render được {stem}: {result.stdout} {result.stderr}')
        shutil.copy2(path, output/path.name)
        entries.append({'id': stem, 'title': title, 'purpose': purpose, 'code': refs,
                        'source_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                        'svg_sha256': hashlib.sha256(target.read_bytes()).hexdigest()})
    verification_dir = Path(verification).resolve().parent
    for path in verification_dir.glob('*.json'):
        shutil.copy2(path, output/path.name)
    manifest = {'generated_at': datetime.now(timezone.utc).isoformat(), 'schema': schema,
                'plantuml_jar_sha256': hashlib.sha256(jar.read_bytes()).hexdigest(),
                'verification': actual, 'diagrams': entries,
                'standards': ['https://www.omg.org/spec/UML/2.5.1/', 'https://plantuml.com/']}
    (output/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    def escape(value):
        return html.escape(str(value), quote=True)
    cards = []
    for entry in entries:
        refs = ''.join(f'<li><code>{escape(r["path"])}:{r["line"]}</code>{" · "+escape(r["symbol"]) if r["symbol"] else ""}</li>' for r in entry['code'])
        cards.append(f'<article id="{entry["id"]}"><h2>{escape(entry["title"])}</h2><p>{escape(entry["purpose"])}</p>'
            f'<a class="preview" href="{entry["id"]}.svg" target="_blank"><img src="{entry["id"]}.svg" alt="{escape(entry["title"])}"></a>'
            f'<div class="actions"><a href="{entry["id"]}.svg" target="_blank">Xem SVG đầy đủ</a><a href="{entry["id"]}.puml" download>Tải mã PlantUML</a></div>'
            f'<details><summary>Đối chiếu với code</summary><ul>{refs}</ul></details></article>')
    nav = ''.join(f'<a href="#{e["id"]}">{escape(e["title"])}</a>' for e in entries)
    state = 'đã duyệt' if actual['latest_report']['dataset_approved'] else 'chờ duyệt'
    body = f'''<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Luồng {escape(actual['ticker'])} và diagram hệ thống</title>
<style>body{{font:15px/1.65 system-ui,sans-serif;background:#f1f5f7;color:#19343d;margin:0}}header,main{{max-width:1200px;margin:auto;padding:30px}}header{{padding-bottom:8px}}h1{{font-size:28px;margin:0 0 12px}}h2{{font-size:21px}}p{{max-width:1000px}}nav,.actions{{display:flex;flex-wrap:wrap;gap:12px}}a{{color:#126e60}}nav a,.actions a{{background:#e8f3ef;border-radius:6px;padding:8px 12px;text-decoration:none}}.notice,article{{background:white;border:1px solid #d7e3e7;border-radius:10px;padding:24px;margin-bottom:24px}}.notice{{border-left:5px solid #298774}}.preview{{display:block;background:#fff;border:1px solid #e1e7ea;max-height:650px;overflow:auto;margin:20px 0}}img{{width:100%;min-width:680px;display:block}}code{{font-size:12px;overflow-wrap:anywhere}}details{{margin-top:16px}}.actions{{align-items:center}}ul{{padding-left:20px}}@media(max-width:700px){{main,header{{padding:16px}}article{{padding:16px}}}}</style>
<header><h1>Luồng {escape(actual['ticker'])} · UC1–UC6</h1><p>Mô hình bám implementation đã chạy; dùng cách đánh số sáu UC trong Báo cáo 3. Bộ này giúp dựng lại trên Astah; file Astah hiện có được giữ nguyên.</p><nav>{nav}</nav></header>
<main><section class="notice"><h2>Phạm vi đã kiểm chứng</h2>
<p>Doanh nghiệp {escape(actual['ticker'])}; giai đoạn {escape(actual['years'])}; các bản SSC đã duyệt {escape(actual['report_ids'])}; bộ cổ tức #{actual['dividend_collection_id']}. Số lượt kiểm tra HTTP: {actual['http_checks']}. Trạng thái chạy kiểm chứng: {escape(actual['workflow_checks'])}.</p>
<p>Bản mới #{actual['latest_report']['run_id']} vẫn {state}; kết quả so sánh với {escape(actual['comparison_peer']['ticker'])} có chế độ xem thử riêng. Kiểm luồng không tự phê duyệt dữ liệu mới hoặc tuyên bố mọi chỉ tiêu đều đủ nguồn.</p>
<p>Quan sát SSC #{actual['observation_id']}: {actual['source_records']} công bố trong các nhóm đã cấu hình. Lịch có {actual['calendar_events']} mốc nguồn; không đồng nhất lịch dự kiến với tiền đã thực nhận.</p>
<p>Snapshot đã mở kiểm tra: #{actual['saved_analysis_id']} · <code>{escape(actual['saved_snapshot_id'])}</code>.</p>
<div class="actions"><a href="trace.json">Dấu vết request/response thực tế</a><a href="verification.json">Kết quả kiểm chứng do code sinh</a><a href="manifest.json">Hash và vị trí code</a><a href="system-diagrams.zip" download>Tải trọn bộ</a></div></section>
{''.join(cards)}
<section class="notice"><h2>Quy ước cần giữ khi đưa vào báo cáo</h2><ul><li>Use Case thể hiện mục tiêu và tương tác ngoài biên; không dùng include/extend làm mũi tên thứ tự màn hình.</li><li>Activity có phân vai và điều kiện nhánh; Sequence giữ đúng actor, lifeline, lời gọi và nhánh alt/loop.</li><li>ERD là mô hình vật lý sinh từ ORM: {schema['tables']} bảng và {schema['foreign_keys']} FK. Chưa có bảng riêng cho các nội dung đang giữ trong JSONB.</li><li>Operator/User là vai trò nghiệp vụ; API hiện chưa cưỡng chế đăng nhập/RBAC. Deployment thể hiện localhost đang chạy.</li><li>Tuyến chính đọc bảng SSC. PDF đính kèm dùng đối chiếu thủ công; không vẽ OCR thành bước tự động của tuyến này.</li><li>Đã kiểm luồng không thay đánh giá chất lượng dữ liệu, nghiệm thu người dùng hoặc xác nhận tiền thực nhận.</li></ul>
<p>Đối chiếu ký pháp: <a href="https://www.omg.org/spec/UML/2.5.1/">OMG UML 2.5.1</a> và <a href="https://plantuml.com/">tài liệu PlantUML</a>. Diagram là mô hình được soạn theo code; kết quả thực nghiệm nằm trong trace và verification được sinh bởi chương trình.</p></section></main></html>'''
    (output/'index.html').write_text(body, encoding='utf-8')
    with zipfile.ZipFile(output/'system-diagrams.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(output.iterdir()):
            if path.is_file() and path.name != 'system-diagrams.zip':
                archive.write(path, path.name)
    return {'diagrams': len(entries), 'schema': schema, 'output': str(output), 'verification': actual['workflow_checks']}


def render(source, output, jar, verification):
    """Chỉ thay bộ bàn giao khi mọi sơ đồ và manifest đã sinh thành công.

    Render lỗi không để SVG mới lẫn với trang/manifest cũ. Thư mục staging
    cùng filesystem cho phép rename nguyên bộ; lỗi rename phục hồi bản trước.
    """
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output or source.is_relative_to(output):
        raise ValueError('Thư mục xuất không được chứa nguồn diagram')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='diagram-render-', dir=output.parent) as temporary:
        folder = Path(temporary)
        staged = folder/'rendered'
        result = _render_bundle(source, staged, jar, verification)
        previous = folder/'previous'
        if output.exists():
            output.rename(previous)
        try:
            staged.rename(output)
        except OSError:
            if previous.exists():
                previous.rename(output)
            raise
    return {**result, 'output': str(output)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--plantuml-jar', type=Path, required=True)
    parser.add_argument('--verification', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(render(args.source_dir, args.output_dir, args.plantuml_jar, args.verification), ensure_ascii=False))


if __name__ == '__main__':
    main()
