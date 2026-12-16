# Financial Platform

Hệ thống thu thập báo cáo tài chính và chứng từ cổ tức của doanh nghiệp niêm yết Việt Nam. Hệ thống lưu số liệu vào PostgreSQL kèm nguồn gốc, rồi cho người dùng phân tích tài chính và cổ tức trên giao diện web.

Có hai vai trò:

- **operator** (người điều hành): thu thập dữ liệu, tải PDF, sửa và duyệt số liệu.
- **investor** (người đầu tư): xem phân tích, so sánh, theo dõi doanh nghiệp và lưu nhận định.

## Chức năng chính

| Nhóm | Việc hệ thống làm | Code chính |
| --- | --- | --- |
| Thu thập và chuẩn hóa | Lấy bảng báo cáo tài chính từ SSC RDP. Đọc PDF bằng Paddle (tìm vùng chữ) và VietOCR (đọc chữ tiếng Việt). Thu thông báo cổ tức từ VSDC và PDF tải lên. Lưu tệp gốc kèm mã băm SHA-256. | `src/backend/collection/`, `src/backend/ocr/`, `src/backend/extraction/` |
| Khai thác và phân tích | Xem từng ô số liệu và mở lại chứng từ nguồn. Sửa và duyệt số. Tính chỉ tiêu, tỷ số, ROE theo DuPont và cầu nối từ lợi nhuận sang dòng tiền kinh doanh. | `src/backend/analytics.py`, `dupont.py`, `cash_flow_bridge.py`, `src/backend/storage/reviews.py` |
| So sánh | Lập nhóm doanh nghiệp, so với trung vị nhóm, tách chênh lệch ROE. | `src/backend/company_catalog.py`, `src/backend/storage/industry_catalog.py` |
| Phân tích cổ tức | Dựng sổ sự kiện cổ tức đã duyệt. Tính DPS theo năm, tỷ lệ chi trả, lợi suất và thử các kịch bản dòng tiền. | `src/backend/dividends/` |
| Theo dõi doanh nghiệp | Danh sách theo dõi, công bố mới trên SSC, lịch sự kiện và đối chiếu hai phiên bản báo cáo. | `src/backend/watchlist.py`, `src/backend/api/routes/watchlist.py` |
| Giao diện và đăng nhập | Đăng nhập bằng phiên cookie, mã CSRF và phân quyền theo vai trò. | `src/backend/api/auth.py`, `src/frontend/src/` |

## Cấu trúc thư mục

```text
src/backend/            Package Python: thu thập, OCR, trích số, phân tích, lưu trữ, API
  api/                  FastAPI: app.py, auth.py, jobs.py (tác vụ chạy nền), routes/
  collection/           Lấy dữ liệu từ SSC RDP, VSDC và PDF tải lên
  ocr/                  detection.py (Paddle), recognition.py (VietOCR)
  extraction/           Dựng bảng và trích chỉ tiêu, thông tin cổ tức
  dividends/            Phân tích cổ tức
  storage/              SQLAlchemy model, repository, migration Alembic
  cli.py, pipeline.py   Lệnh chạy từng bước và chạy cả luồng
src/frontend/           React 19 + TypeScript + Vite
tests/backend/          Kiểm thử pytest
tests/frontend/         Kiểm thử bằng node --test
config/                 Cấu hình chạy, danh mục nguồn, lock phụ thuộc và model
scripts/                setup_local_runtime.py, setup_local_database.py: dựng môi trường và database
                        check_data_coverage.py, verify_company_workflow.py: kiểm dữ liệu và các UC qua API
                        render_system_diagrams.py: vẽ sơ đồ UML và ERD từ model database
```

Dữ liệu sinh ra khi chạy (tệp gốc, kết quả OCR, môi trường Python, model, database) nằm trong `var/`. Thư mục này không đưa lên git.

## Yêu cầu

- macOS hoặc Linux. Có `config/pipeline.windows.json` cho Windows.
- Python 3.12 và [`uv`](https://docs.astral.sh/uv/).
- PostgreSQL 18 trở lên, cần các lệnh `initdb`, `pg_ctl`, `psql`, `createdb`.
- Node.js 24.16 và npm 12.2. File `src/frontend/.npmrc` bật `engine-strict`, nên npm từ chối cài khi sai phiên bản.

## Cài đặt

**1. Môi trường Python và model OCR.** Script tạo hai môi trường riêng trong `var/runtime/`:

- `paddle`: phát hiện vùng chữ.
- `venv`: VietOCR, đồng thời chạy API và pytest.

Script cũng tải model và kiểm mã băm theo `config/*-model.lock.json`.

```bash
python3.12 scripts/setup_local_runtime.py --python "$(which python3.12)"
```

**2. Database.** Script tạo cluster PostgreSQL riêng của project ở cổng 55433. Thông tin kết nối được ghi vào `var/runtime/database.env`. Chạy lại script không xóa dữ liệu cũ.

```bash
python3.12 scripts/setup_local_database.py
```

```bash
PYTHONPATH=src var/runtime/venv/bin/python -m backend.cli migrate --config config/pipeline.json
```

**3. Tài khoản đăng nhập.** Tạo file `var/runtime/auth.env`. API đọc file này lúc khởi động. Cần ít nhất một tài khoản `operator`, một tài khoản `investor`, khóa phiên dài tối thiểu 32 byte và mật khẩu dài tối thiểu 12 ký tự.

```text
FDP_AUTH_SESSION_SECRET=<chuỗi ngẫu nhiên, ít nhất 32 ký tự>
FDP_AUTH_USERS=[{"username":"operator","password":"<mật khẩu>","role":"operator"},{"username":"investor","password":"<mật khẩu>","role":"investor"}]
```

**4. Frontend.**

```bash
npm --prefix src/frontend ci
```

## Chạy

API chạy ở `http://127.0.0.1:8000`:

```bash
PYTHONPATH=src var/runtime/venv/bin/python -m backend.api.app --config config/pipeline.json
```

Giao diện chạy ở `http://127.0.0.1:5173`. Vite chuyển mọi yêu cầu `/api` sang API. Muốn đổi địa chỉ API thì đặt biến `FINANCIAL_API_URL`.

```bash
npm --prefix src/frontend run dev
```

Có thể thu thập và lưu dữ liệu bằng dòng lệnh, không cần giao diện. Ví dụ với báo cáo năm 2025 của VNM:

```bash
PYTHONPATH=src var/runtime/venv/bin/python -m backend.pipeline --config config/pipeline.json --ticker VNM --year 2025
```

- `--source`: chọn nguồn, gồm `ssc`, `pdf`, `ssc-pdf` hoặc `ssc-first`.
- `--pdf`: chỉ định tệp PDF cần xử lý.
- `--resume`: chạy tiếp lần chạy trước.

Muốn chạy riêng từng bước (collect, process-ssc, import-pdf, collect-dividends, …) thì dùng `python -m backend.cli <bước> --config config/pipeline.json`.

## Kiểm thử

```bash
PYTHONPATH=src var/runtime/venv/bin/python -m pytest
```

```bash
npm --prefix src/frontend run check
```

```bash
npm --prefix src/frontend test
```

## Nguồn dữ liệu

- **SSC RDP:** bảng báo cáo tài chính và danh mục công bố thông tin.
- **VSDC:** thông báo quyền và chứng từ cổ tức.
- **PDF báo cáo tài chính do người điều hành tải lên:** đọc bằng OCR.

Danh mục nguồn theo từng doanh nghiệp nằm ở `config/report-sources.json`. Địa chỉ tệp PDF được tìm ra từ danh mục nguồn, không ghi sẵn trong cấu hình.
