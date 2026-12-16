import { useEffect, useState, useRef } from "react";
import { get } from "../api";
import { useJob } from "../hooks/useJob";
import { date } from "../display";
import { money, sourceName } from "../formatting";
import { reviewName } from "../analytics";
import type {
  DataIssue,
  ReviewTarget,
  CompanySearchResult,
  CatalogReport,
  Job,
} from "../types";

function IssueSourceSelection({
  ticker,
  disabled,
  onCollect,
}: {
  ticker: string;
  disabled: boolean;
  onCollect: (record: CatalogReport) => void;
}) {
  const [requested, setRequested] = useState(false);
  const [catalog, setCatalog] = useState<CompanySearchResult | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!requested) return;
    const controller = new AbortController();
    get<CompanySearchResult>(
      `/companies/search?ticker=${encodeURIComponent(ticker)}`,
      controller.signal,
    )
      .then((value) => {
        if (!controller.signal.aborted) setCatalog(value);
      })
      .catch((e: Error) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [requested, ticker]);
  return (
    <section className="panel issue-source-selection">
      <h3>Chọn tin SSC để thu lại</h3>
      <p>
        Khi hệ thống không phân biệt được phiên bản, tra danh mục của {ticker}{" "}
        và chọn đúng tin. Năm và phạm vi tiếp tục được kiểm tra từ biểu mẫu SSC,
        không suy từ ngày đăng.
      </p>
      {!requested && (
        <button
          className="button"
          disabled={disabled}
          onClick={() => setRequested(true)}
        >
          Tra danh mục SSC
        </button>
      )}
      {requested && !catalog && !error && (
        <p role="status">Đang đọc danh mục SSC…</p>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
          <button
            className="text-button"
            onClick={() => {
              setRequested(false);
              setError("");
            }}
          >
            Đặt lại tra cứu
          </button>
        </p>
      )}
      {catalog && (
        <div
          className="table-scroll issue-targets"
          role="region"
          tabIndex={0}
          aria-label="Tin SSC để thu lại"
        >
          <table>
            <thead>
              <tr>
                <th>Loại tin</th>
                <th>Trích yếu</th>
                <th>Ngày đăng</th>
                <th>Thao tác</th>
              </tr>
            </thead>
            <tbody>
              {catalog.reports.map((record) => (
                <tr key={record.record_id}>
                  <td>{record.report_type}</td>
                  <td>{record.summary}</td>
                  <td>{record.published_at}</td>
                  <td>
                    <button
                      className="button"
                      disabled={disabled}
                      onClick={() => onCollect(record)}
                    >
                      Thu tin này
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!catalog.reports.length && (
            <p>Chưa tìm thấy tin phù hợp; không tự chọn tài liệu khác.</p>
          )}
        </div>
      )}
    </section>
  );
}

export function DataIssueDetail({
  issue,
  onReview,
}: {
  issue: DataIssue;
  onReview: (issue: DataIssue, target: ReviewTarget) => void;
}) {
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    panel.current?.scrollIntoView({
      behavior: "smooth",
      block: "start",
      inline: "nearest",
    });
  }, [issue.id]);
  return (
    <section
      ref={panel}
      className="panel issue-detail"
      aria-label="Chi tiết mục đối chiếu"
    >
      <h3>{issue.title}</h3>
      <p>
        <strong>{issue.ticker}</strong> ·{" "}
        {issue.fiscal_year ?? "Chưa xác định năm"}
        {issue.run_id ? ` · Bản #${issue.run_id}` : " · Chưa tạo bản dữ liệu"}
      </p>
      <p>{issue.detail}</p>
      {issue.resolution && <p role="status">{issue.resolution}</p>}
      {issue.job ? (
        <details>
          <summary>Thông tin công việc</summary>
          <p>
            Bước: {issue.job.stage} · Mã công việc: {issue.job.id}
            {issue.job.error_code ? ` · Mã lỗi: ${issue.job.error_code}` : ""}
          </p>
          {issue.job.end_year && (
            <p>
              Giai đoạn: {issue.job.year}–{issue.job.end_year} · Ngày chốt:{" "}
              {issue.job.as_of || "tại lần chạy"}.
            </p>
          )}
        </details>
      ) : (
        <>
          {!!issue.sources?.length && (
            <div
              className="table-scroll issue-targets"
              role="region"
              tabIndex={0}
              aria-label="Số của cùng chỉ tiêu ở các nguồn"
            >
              <table>
                <thead>
                  <tr>
                    <th>Nguồn / bản</th>
                    <th className="numeric">Số đang dùng (VND)</th>
                    <th>Trạng thái duyệt</th>
                  </tr>
                </thead>
                <tbody>
                  {issue.sources.map((source) => (
                    <tr
                      key={source.run_id}
                      aria-current={source.run_id === issue.run_id || undefined}
                    >
                      <th scope="row">
                        {sourceName(source.pipeline)} · Bản #{source.run_id}
                      </th>
                      <td className="numeric">{money(source.value)}</td>
                      <td>{reviewName(source.review_status)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {issue.metric_code && (
            <button
              className="button"
              onClick={() =>
                onReview(issue, { metric_code: issue.metric_code! })
              }
            >
              Đối chiếu chỉ tiêu
            </button>
          )}
          {!!issue.targets.length && (
            <div
              className="table-scroll issue-targets"
              role="region"
              tabIndex={0}
              aria-label="Các ô liên quan đến sai lệch"
            >
              <table>
                <thead>
                  <tr>
                    <th>Bảng / dòng</th>
                    <th>Cột</th>
                    <th>Số nguồn</th>
                    <th>Số đang dùng</th>
                    <th>Thao tác</th>
                  </tr>
                </thead>
                <tbody>
                  {issue.targets.map((target, index) => (
                    <tr
                      key={`${target.statement_key}:${target.row_position}:${target.column_position}:${index}`}
                    >
                      <th scope="row">
                        {target.statement_key} · {target.row_code}
                        <small>{target.row_label}</small>
                      </th>
                      <td>
                        {target.column_label}
                        <small>{target.unit || "Chưa rõ đơn vị"}</small>
                      </td>
                      <td>{target.raw_value || "Trống trong nguồn"}</td>
                      <td>{target.used_value || "Chưa có giá trị"}</td>
                      <td>
                        <button
                          className="text-button"
                          onClick={() => onReview(issue, target)}
                        >
                          Đến ô đối chiếu
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {!issue.metric_code && !issue.targets.length && (
            <>
              <p>
                Chưa xác định được ô nguồn. Kiểm tra chứng từ và chạy lại thu
                thập/chuẩn hóa; hệ thống không tự gán vị trí hoặc điền số.
              </p>
              <button
                className="button"
                onClick={() => onReview(issue, issue.review_target || {})}
              >
                Mở báo cáo để đối chiếu
              </button>
            </>
          )}
        </>
      )}
    </section>
  );
}

type Queue = {
  items: DataIssue[];
  counts: { open: number; resolved: number };
  reports_checked: number;
  categories: Record<string, string>;
  warnings: string[];
  job_running: boolean;
};
export function DataIssues({
  revision,
  onChanged,
  onReview,
}: {
  revision: number;
  onChanged: (job: Job) => void;
  onReview: (issue: DataIssue, target: ReviewTarget) => void;
}) {
  const [data, setData] = useState<Queue | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [history, setHistory] = useState(false);
  const [resolved, setResolved] = useState(false);
  const [ticker, setTicker] = useState("");
  const [year, setYear] = useState("");
  const [category, setCategory] = useState("");
  const [selected, setSelected] = useState("");
  const [refresh, setRefresh] = useState(0);
  const {
    job,
    busy,
    error: jobError,
    start,
  } = useJob("data-issues-job", (finished) => {
    setRefresh((v) => v + 1);
    onChanged(finished);
  });
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    get<Queue>(
      `/data-issues?include_history=${history}&include_resolved=${resolved}`,
      controller.signal,
    )
      .then((value) => {
        if (!controller.signal.aborted) setData(value);
      })
      .catch((e: Error) => {
        if (!controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [revision, history, resolved, refresh]);
  const rows = (data?.items || []).filter(
    (item) =>
      (!ticker || item.ticker === ticker) &&
      (!year || String(item.fiscal_year) === year) &&
      (!category || item.category === category),
  );
  const chosen = rows.find((item) => item.id === selected);
  useEffect(() => {
    if (!data?.job_running || busy) return;
    const timer = window.setTimeout(() => setRefresh((v) => v + 1), 3000);
    return () => window.clearTimeout(timer);
  }, [data?.job_running, busy, refresh]);
  return (
    <div className="data-issues">
      <section
        className="panel issue-queue"
        aria-label="Lỗi và đối chiếu dữ liệu"
        aria-busy={loading}
      >
        <div className="panel-heading">
          <div>
            <h2>Lỗi & đối chiếu</h2>
            <p>
              Tập hợp lỗi công việc và các số cần đối chiếu. Chọn một mục để xem
              các ô liên quan, không cần tìm từng chỉ tiêu trong báo cáo.
            </p>
          </div>
          <button
            className="button"
            disabled={loading}
            onClick={() => setRefresh((v) => v + 1)}
          >
            Kiểm tra lại
          </button>
        </div>
        <p className="support-text">
          {history
            ? "Đang kiểm tra mọi phiên bản."
            : "Mặc định kiểm tra bản mới nhất theo doanh nghiệp, năm và nguồn."}{" "}
          Trạng thái cập nhật theo số và quyết định hiện hành; hoàn tất công
          việc không có nghĩa số đã được duyệt.
        </p>
        <div className="issue-options">
          <label>
            <input
              type="checkbox"
              checked={history}
              onChange={(e) => setHistory(e.target.checked)}
            />{" "}
            Tất cả phiên bản
          </label>
          <label>
            <input
              type="checkbox"
              checked={resolved}
              onChange={(e) => setResolved(e.target.checked)}
            />{" "}
            Gồm mục đã xử lý / đã chạy lại
          </label>
        </div>
        <div className="issue-filters">
          <label>
            Doanh nghiệp
            <select
              aria-label="Doanh nghiệp có lỗi"
              value={ticker}
              onChange={(e) => setTicker(e.target.value)}
            >
              <option value="">Tất cả doanh nghiệp</option>
              {[
                ...new Set([
                  ...(data?.items || []).map((i) => i.ticker),
                  ...(ticker ? [ticker] : []),
                ]),
              ]
                .sort()
                .map((t) => (
                  <option key={t}>{t}</option>
                ))}
            </select>
          </label>
          <label>
            Năm
            <select
              aria-label="Năm cần đối chiếu"
              value={year}
              onChange={(e) => setYear(e.target.value)}
            >
              <option value="">Tất cả năm</option>
              {[
                ...new Set([
                  ...(data?.items || [])
                    .filter((i) => i.fiscal_year !== null)
                    .map((i) => String(i.fiscal_year)),
                  ...(year ? [year] : []),
                ]),
              ]
                .sort()
                .reverse()
                .map((y) => (
                  <option key={y}>{y}</option>
                ))}
            </select>
          </label>
          <label>
            Loại vấn đề
            <select
              aria-label="Loại vấn đề dữ liệu"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              <option value="">Tất cả loại</option>
              {Object.entries(data?.categories || {}).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <button
            className="text-button"
            disabled={!ticker && !year && !category}
            onClick={() => {
              setTicker("");
              setYear("");
              setCategory("");
            }}
          >
            Bỏ bộ lọc
          </button>
        </div>
        {loading && (
          <p role="status">Đang kiểm tra dữ liệu và lịch sử công việc…</p>
        )}
        {error && (
          <p className="error" role="alert">
            Không tải được danh sách đối chiếu: {error}
          </p>
        )}
        {!loading && !error && data && (
          <>
            <p role="status">
              {data.counts.open} mục cần xử lý · {data.reports_checked} bản đã
              kiểm tra · {rows.length} mục theo bộ lọc.
            </p>
            {data.warnings.map((warning) => (
              <p className="notice" role="status" key={warning}>
                {warning}
              </p>
            ))}
            <div
              className="table-scroll issue-list"
              role="region"
              tabIndex={0}
              aria-label="Danh sách lỗi cần đối chiếu"
            >
              <table>
                <thead>
                  <tr>
                    <th>Doanh nghiệp / kỳ</th>
                    <th>Vấn đề</th>
                    <th>Trạng thái</th>
                    <th>Thao tác</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((issue) => (
                    <tr
                      key={issue.id}
                      className={selected === issue.id ? "selected" : ""}
                    >
                      <th scope="row">
                        {issue.ticker} · {issue.fiscal_year ?? "Chưa rõ năm"}
                        <small>
                          {issue.run_id
                            ? `Bản #${issue.run_id}`
                            : "Chưa có bản dữ liệu"}{" "}
                          · {date(issue.created_at)}
                        </small>
                      </th>
                      <td>
                        {issue.title}
                        <small>{data.categories[issue.category]}</small>
                      </td>
                      <td>
                        {issue.status === "open"
                          ? "Cần xử lý"
                          : issue.job
                            ? "Đã chạy lại"
                            : "Đã kiểm tra lại"}
                      </td>
                      <td>
                        <button
                          className="text-button"
                          aria-pressed={selected === issue.id}
                          onClick={() => setSelected(issue.id)}
                        >
                          Xem vấn đề
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!rows.length && (
                <p className="empty">
                  Không có mục theo phạm vi và bộ lọc đang chọn. Điều này không
                  thay thế việc duyệt báo cáo.
                </p>
              )}
            </div>
          </>
        )}
      </section>
      {!loading && !error && chosen && (
        <>
          <DataIssueDetail issue={chosen} onReview={onReview} />
          {!chosen.job &&
            chosen.run_id &&
            chosen.pipeline === "ssc_html_statements_v1" &&
            chosen.status === "open" && (
              <div className="issue-retry">
                <button
                  className="button"
                  disabled={busy || Boolean(data?.job_running)}
                  onClick={() => {
                    void start({ action: "normalize", run_id: chosen.run_id });
                  }}
                >
                  Chuẩn hóa lại từ nguồn đã lưu
                </button>
                <p>
                  Dùng lại nguồn của bản #{chosen.run_id}; kết quả chạy lại
                  không tự kế thừa quyết định duyệt.
                </p>
              </div>
            )}
          {chosen.job && chosen.retry && (
            <div className="issue-retry">
              <button
                className="button"
                disabled={
                  busy || data?.job_running || chosen.status === "resolved"
                }
                onClick={() => {
                  void start(chosen.retry);
                }}
              >
                Chạy lại công việc này
              </button>
              <p>
                Giữ nguyên bản dữ liệu trước; lần chạy lại vẫn phải qua kiểm tra
                và duyệt.
              </p>
            </div>
          )}
          {chosen.job?.action === "collect" && chosen.status === "open" && (
            <IssueSourceSelection
              key={chosen.id}
              ticker={chosen.ticker}
              disabled={busy || Boolean(data?.job_running)}
              onCollect={(record) => {
                void start({
                  action: "collect",
                  ticker: chosen.ticker,
                  record_id: record.record_id,
                });
              }}
            />
          )}
        </>
      )}
      {job && (
        <p role="status">
          {job.ticker} ·{" "}
          {job.status === "running" ? "Đang chạy lại" : "Kết quả chạy lại"}:{" "}
          {job.message}
        </p>
      )}
      {jobError && (
        <p className="error" role="alert">
          {jobError}
        </p>
      )}
    </div>
  );
}
