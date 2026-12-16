import { useEffect, useMemo, useState } from "react";
import { Plus, RefreshCw, Trash2 } from "lucide-react";
import { apiUrl, get, post, remove } from "../api";
import { money } from "../formatting";
import { useJob } from "../hooks/useJob";
import { date } from "../display";
import { analysisReasons } from "../analytics";
import { isSscReport } from "../reportSelection";
import type { ReportSummary } from "../types";
import {
  disclosureCanCollect,
  filterEvents,
  watchReasons,
  retainVersionPair,
  companyDigest,
  type WatchWorkspace as Workspace,
  type VersionComparison,
} from "../watchlist";

export function WatchWorkspace({
  reports,
  onOpen,
  onAnalyze,
  onChanged,
  canManage = false,
}: {
  reports: ReportSummary[];
  onOpen: (runId: number) => void;
  onAnalyze: (report: ReportSummary) => void;
  onChanged: () => void;
  canManage?: boolean;
}) {
  const [data, setData] = useState<Workspace>({
    companies: [],
    events: [],
    reports: [],
  });
  // Ngày theo giờ máy người dùng (YYYY-MM-DD) để chọn mốc quyền sắp tới.
  const today = new Date().toLocaleDateString("sv-SE");
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false);
  const [ticker, setTicker] = useState("");
  const [selected, setSelected] = useState("");
  const [view, setView] = useState<"disclosures" | "calendar" | "versions">(
    "disclosures",
  );
  const {
    job,
    busy,
    error: jobError,
    start,
  } = useJob(
    "financial-watch-job",
    () => {
      setRevision((value) => value + 1);
      onChanged();
    },
    canManage,
  );
  const [search, setSearch] = useState("");
  const [newOnly, setNewOnly] = useState(false);
  const [limit, setLimit] = useState(50);
  const [from, setFrom] = useState("");
  const [until, setUntil] = useState("");
  const [showCanceled, setShowCanceled] = useState(false);
  const [period, setPeriod] = useState("");
  const [pair, setPair] = useState({ before: "", after: "" });
  const { before, after } = pair;
  const [mode, setMode] = useState<"approved" | "preview">("approved");
  const [comparison, setComparison] = useState<VersionComparison | null>(null);
  const [comparisonError, setComparisonError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    get<Workspace>("/watchlist", controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) {
          setData(value);
          setError("");
        }
      })
      .catch((e: Error) => {
        if (!controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [revision, reports]);
  const companies = data.companies.filter(
    (c) => !selected || c.ticker === selected,
  );
  const records = companies
    .flatMap((c) => c.disclosures.records)
    .filter(
      (r) =>
        (!newOnly || r.newly_observed) &&
        `${r.ticker} ${r.report_type} ${r.summary}`
          .toLocaleLowerCase("vi")
          .includes(search.toLocaleLowerCase("vi")),
    )
    .sort((a, b) => {
      const day = (value: string) => value.split("/").reverse().join("-");
      return (
        day(b.published_at).localeCompare(day(a.published_at)) ||
        a.ticker.localeCompare(b.ticker)
      );
    });
  const events = filterEvents(data.events, selected, from, until, showCanceled);
  const periods = [
    ...new Set(
      data.reports
        .filter((r) => !selected || r.ticker === selected)
        .map((r) => `${r.ticker}:${r.fiscal_year}`),
    ),
  ].sort();
  const versions = useMemo(
    () =>
      data.reports
        .filter((r) => `${r.ticker}:${r.fiscal_year}` === period)
        .sort(
          (a, b) =>
            a.created_at.localeCompare(b.created_at) || a.run_id - b.run_id,
        ),
    [data.reports, period],
  );
  useEffect(() => {
    if (!periods.includes(period)) setPeriod(periods[0] || "");
  }, [periods.join(","), period]);
  useEffect(() => {
    setPair((current) => retainVersionPair(versions, current));
  }, [versions]);
  useEffect(() => {
    setComparison(null);
    setComparisonError("");
    if (
      !before ||
      !after ||
      before === after ||
      ![before, after].every((id) =>
        versions.some((r) => String(r.run_id) === id),
      )
    )
      return;
    const controller = new AbortController();
    get<VersionComparison>(
      `/report-comparison?before_id=${before}&after_id=${after}&mode=${mode}`,
      controller.signal,
    )
      .then((value) => {
        if (!controller.signal.aborted) setComparison(value);
      })
      .catch((e: Error) => {
        if (!controller.signal.aborted) setComparisonError(e.message);
      });
    return () => controller.abort();
  }, [before, after, mode, versions]);
  async function add() {
    if (!ticker.trim() || adding) return;
    setAdding(true);
    setError("");
    try {
      await post("/watchlist", { ticker: ticker.trim().toUpperCase() });
      setTicker("");
      setRevision((v) => v + 1);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setAdding(false);
    }
  }
  async function unwatch(code: string) {
    try {
      await remove(`/watchlist/${code}`, {});
      if (selected === code) setSelected("");
      setRevision((v) => v + 1);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  const cell = (value: { value: string | null; reason?: string | null }) =>
    value.value === null ? (
      <span
        title={
          analysisReasons[value.reason || ""] ||
          value.reason ||
          "Chưa đủ dữ liệu"
        }
      >
        —
      </span>
    ) : (
      money(value.value)
    );
  return (
    <div className="content analytics-workspace watch-workspace">
      <div className="page-heading">
        <div>
          <h1>Theo dõi doanh nghiệp và sự kiện</h1>
          <p>Công bố SSC và lịch quyền của những doanh nghiệp bạn chọn.</p>
        </div>
      </div>
      <section className="panel analysis-section">
        <h2>Danh sách theo dõi</h2>
        <form
          className="analysis-actions"
          onSubmit={(e) => {
            e.preventDefault();
            void add();
          }}
        >
          <label>
            Mã doanh nghiệp
            <input
              aria-label="Mã doanh nghiệp theo dõi"
              list="watch-companies"
              value={ticker}
              maxLength={12}
              onChange={(e) => setTicker(e.target.value.toUpperCase())}
            />
          </label>
          <datalist id="watch-companies">
            {[...new Set(reports.map((r) => r.ticker))].sort().map((code) => (
              <option key={code} value={code} />
            ))}
          </datalist>
          <button
            className="button primary"
            disabled={adding || !/^[A-Z0-9]{1,12}$/.test(ticker.trim())}
          >
            <Plus size={16} />
            {adding ? "Đang thêm…" : "Thêm theo dõi"}
          </button>
        </form>
        {(error || jobError) && (
          <p className="error" role="alert">
            {error || jobError}
          </p>
        )}
        {loading && <p role="status">Đang tải danh sách…</p>}
        {!loading && !data.companies.length && !error && (
          <p>
            Chưa theo dõi doanh nghiệp nào. Thêm mã để bắt đầu; hệ thống không
            tự chọn thay bạn.
          </p>
        )}
        {job && (
          <p role="status">
            {job.ticker} · {job.message}{" "}
            {job.status === "running"
              ? "Đang thực hiện…"
              : job.status === "failed"
                ? "Công việc chưa hoàn tất."
                : ""}
          </p>
        )}
        <div className="watch-company-grid">
          {data.companies.map((company) => (
            <article className="watch-company" key={company.ticker}>
              <strong>{company.ticker}</strong>
              <p>{company.company_name}</p>
              <p className="support-text">
                {company.disclosures.observed_at
                  ? `Đọc danh mục: ${date(company.disclosures.observed_at)}`
                  : "Chưa cập nhật danh mục SSC"}
              </p>
              <CompanyDigest
                digest={companyDigest(
                  company,
                  data.events,
                  data.reports,
                  today,
                )}
              />
              <div className="analysis-actions">
                {canManage && (
                  <button
                    className="button"
                    disabled={busy}
                    onClick={() =>
                      void start({
                        action: "refresh-watch",
                        ticker: company.ticker,
                      })
                    }
                  >
                    <RefreshCw size={15} />
                    Cập nhật SSC
                  </button>
                )}
                <button
                  className="text-button"
                  disabled={busy}
                  onClick={() => void unwatch(company.ticker)}
                  aria-label={`Bỏ theo dõi ${company.ticker}`}
                >
                  <Trash2 size={15} />
                  Bỏ theo dõi
                </button>
              </div>
            </article>
          ))}
        </div>
      </section>
      {data.companies.length > 0 && (
        <>
          <section className="panel analysis-section">
            <div className="analysis-actions">
              <label>
                Doanh nghiệp
                <select
                  aria-label="Doanh nghiệp đang theo dõi"
                  value={selected}
                  onChange={(e) => {
                    setSelected(e.target.value);
                    setLimit(50);
                  }}
                >
                  <option value="">Tất cả đang theo dõi</option>
                  {data.companies.map((c) => (
                    <option key={c.ticker}>{c.ticker}</option>
                  ))}
                </select>
              </label>
            </div>
            <div
              className="tabbar"
              role="tablist"
              aria-label="Nội dung theo dõi"
            >
              {(
                [
                  ["disclosures", "Công bố SSC"],
                  ["calendar", "Lịch sự kiện"],
                  ["versions", "Đối chiếu phiên bản"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  role="tab"
                  aria-selected={view === key}
                  className={view === key ? "active" : ""}
                  onClick={() => setView(key)}
                >
                  {label}
                </button>
              ))}
            </div>
            {view === "disclosures" && (
              <>
                <p>
                  Danh mục được đọc khi bạn bấm Cập nhật SSC. “Mới ghi nhận” là
                  tin xuất hiện thêm giữa hai lần đọc đủ cùng nhóm nguồn; lần
                  đầu tạo mốc so sánh. Ngày công bố và ngày thu được giữ riêng.
                </p>
                {companies.map((company) => (
                  <div className="watch-source-status" key={company.ticker}>
                    <strong>{company.ticker}</strong>
                    {" · "}
                    {company.disclosures.status === "incomplete"
                      ? "Lần cập nhật gần nhất chưa đủ; đang giữ danh mục đủ trước đó."
                      : company.disclosures.baseline
                        ? "Đây là mốc quan sát đầu tiên."
                        : company.disclosures.observed_at
                          ? `${company.disclosures.new_count} tin mới ghi nhận từ ${date(company.disclosures.previous_observed_at)}.`
                          : "Chưa có quan sát danh mục."}
                    <p className="support-text">
                      Nhóm đã đọc:{" "}
                      {company.disclosures.requested_sections
                        .map((s) => s || "Báo cáo tài chính")
                        .join(", ") || "Chưa có"}
                      . Không bao phủ mọi nhóm công bố trên thị trường.
                    </p>
                    {company.disclosures.not_seen_count > 0 && (
                      <p>
                        {company.disclosures.not_seen_count} tin cũ không còn
                        thấy trong lần đọc này; chưa kết luận là hủy hoặc thay
                        thế.
                      </p>
                    )}
                    {company.disclosures.errors.map((error) => (
                      <p key={`${error.section}:${error.reason}`}>
                        Chưa đọc được {error.section || "Báo cáo tài chính"}:{" "}
                        {watchReasons[error.reason] ||
                          "Chưa hoàn tất đọc nguồn"}
                        .
                      </p>
                    ))}
                    {company.disclosures.observation_id && (
                      <a
                        className="text-button"
                        href={apiUrl(
                          `/watchlist/${company.ticker}/observations/${company.disclosures.observation_id}/source`,
                        )}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Xem danh mục nguồn đã lưu
                      </a>
                    )}
                  </div>
                ))}
                <div className="analysis-actions">
                  <label>
                    Tìm trong công bố
                    <input
                      value={search}
                      onChange={(e) => {
                        setSearch(e.target.value);
                        setLimit(50);
                      }}
                    />
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={newOnly}
                      onChange={(e) => setNewOnly(e.target.checked)}
                    />
                    Chỉ tin mới ghi nhận
                  </label>
                </div>
                <p>{records.length} công bố khớp lựa chọn.</p>
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>Ngày công bố</th>
                        <th>Doanh nghiệp</th>
                        <th>Công bố</th>
                        <th>Nguồn và dữ liệu</th>
                      </tr>
                    </thead>
                    <tbody>
                      {records.slice(0, limit).map((record) => {
                        const report = data.reports.find(
                          (r) =>
                            r.ticker === record.ticker &&
                            r.selected_record_id === record.record_id,
                        );
                        return (
                          <tr
                            key={`${record.ticker}:${record.section}:${record.record_id}`}
                          >
                            <td>{record.published_at}</td>
                            <td>
                              {record.ticker}
                              {record.newly_observed && (
                                <small> · Mới ghi nhận</small>
                              )}
                            </td>
                            <td>
                              <strong>{record.report_type}</strong>
                              <p>{record.summary}</p>
                            </td>
                            <td>
                              <a
                                href={record.catalog_url}
                                target="_blank"
                                rel="noreferrer"
                              >
                                Tra danh mục SSC
                              </a>
                              {report ? (
                                <div className="analysis-actions">
                                  <button
                                    className="text-button"
                                    onClick={() => onOpen(report.run_id)}
                                  >
                                    Xem bảng SSC #{report.run_id}
                                  </button>
                                  <button
                                    className="button"
                                    disabled={!isSscReport(report)}
                                    title={
                                      !isSscReport(report)
                                        ? "Phân tích chính dùng bảng SSC đã xác minh."
                                        : undefined
                                    }
                                    onClick={() => onAnalyze(report)}
                                  >
                                    Phân tích bản này
                                  </button>
                                </div>
                              ) : (
                                canManage &&
                                disclosureCanCollect(record) && (
                                  <button
                                    className="button"
                                    disabled={busy}
                                    onClick={() =>
                                      void start({
                                        action: "collect",
                                        ticker: record.ticker,
                                        record_id: record.record_id,
                                      })
                                    }
                                  >
                                    Thu bảng SSC
                                  </button>
                                )
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                {records.length > limit && (
                  <button
                    className="button"
                    onClick={() => setLimit((v) => v + 50)}
                  >
                    Xem thêm công bố
                  </button>
                )}
              </>
            )}
            {view === "calendar" && (
              <>
                <p>
                  Lịch dùng thông báo VSDC đã thu; ngày quyền còn thiếu cần
                  chứng từ chính thức. Bản lịch sử giữ nguồn ban đầu. khi có.
                  Lịch thanh toán là dự kiến theo thông báo, chưa xác nhận tiền
                  thực trả; ngày đăng ký dự họp không phải ngày họp.
                </p>
                {companies.map((company) => (
                  <p className="support-text" key={company.ticker}>
                    {company.ticker}:{" "}
                    {company.dividend_collection_id
                      ? `nguồn quyền #${company.dividend_collection_id}, chốt đến ${company.dividend_as_of}.`
                      : "Chưa thu nguồn quyền; danh sách trống không chứng minh không có sự kiện."}
                  </p>
                ))}
                <div className="analysis-actions">
                  <label>
                    Từ ngày
                    <input
                      type="date"
                      value={from}
                      onChange={(e) => setFrom(e.target.value)}
                    />
                  </label>
                  <label>
                    Đến ngày
                    <input
                      type="date"
                      value={until}
                      onChange={(e) => setUntil(e.target.value)}
                    />
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      checked={showCanceled}
                      onChange={(e) => setShowCanceled(e.target.checked)}
                    />
                    Hiện cả sự kiện đã hủy
                  </label>
                </div>
                {from && until && from > until ? (
                  <p role="alert">Ngày kết thúc phải từ ngày bắt đầu trở đi.</p>
                ) : (
                  <div className="table-scroll">
                    <table>
                      <thead>
                        <tr>
                          <th>Ngày</th>
                          <th>Doanh nghiệp</th>
                          <th>Mốc và sự kiện</th>
                          <th>Trạng thái và nguồn</th>
                        </tr>
                      </thead>
                      <tbody>
                        {events.map((event) => (
                          <tr key={event.id}>
                            <td>{event.date}</td>
                            <td>{event.ticker}</td>
                            <td>
                              <strong>
                                {event.meeting_record_only
                                  ? "Ngày đăng ký dự họp/lấy ý kiến"
                                  : event.label}
                              </strong>
                              <p>{event.title}</p>
                              {event.profit_years.length > 0 && (
                                <small>
                                  Năm lợi nhuận: {event.profit_years.join(", ")}
                                </small>
                              )}
                            </td>
                            <td>
                              <p>
                                {event.status === "canceled"
                                  ? "Đã hủy theo quyết định đối chiếu"
                                  : event.review_status === "approved"
                                    ? "Đã duyệt nguồn"
                                    : "Chờ đối chiếu nguồn"}
                              </p>
                              {event.original_date &&
                                event.original_date !== event.date && (
                                  <p>
                                    Lịch đã sửa sau đối chiếu; lịch gốc:{" "}
                                    {event.original_date}.
                                  </p>
                                )}
                              {event.pending_amendments.length > 0 && (
                                <p>
                                  Có thông báo sửa chưa giải quyết trong bộ
                                  nguồn; cần đối chiếu lịch.
                                </p>
                              )}
                              <a
                                href={apiUrl(
                                  `/dividend-collections/${event.collection_id}/sources/${event.source.sha256}`,
                                )}
                                target="_blank"
                                rel="noreferrer"
                              >
                                {event.source.provider === "cafef"
                                  ? "Ngày quyền từ CafeF"
                                  : "Thông báo nguồn"}
                              </a>
                              {event.amendment_sources.map((source) => (
                                <p key={source.sha256}>
                                  <a
                                    href={apiUrl(
                                      `/dividend-collections/${event.collection_id}/sources/${source.sha256}`,
                                    )}
                                    target="_blank"
                                    rel="noreferrer"
                                  >
                                    Chứng từ sửa lịch/sự kiện
                                  </a>
                                </p>
                              ))}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {!events.length && (
                      <p>Chưa có mốc ngày có nguồn khớp lựa chọn.</p>
                    )}
                  </div>
                )}
              </>
            )}
            {view === "versions" && (
              <>
                <p>
                  Đối chiếu các chỉ tiêu nền giữa hai bản SSC cùng doanh nghiệp,
                  năm và phạm vi. Bản trước và bản sau do bạn chọn; thứ tự thu
                  không chứng minh quan hệ thay thế.
                </p>
                <div className="analysis-actions">
                  <label>
                    Doanh nghiệp và năm
                    <select
                      aria-label="Doanh nghiệp và năm"
                      value={period}
                      onChange={(e) => setPeriod(e.target.value)}
                    >
                      <option value="">Chọn kỳ</option>
                      {periods.map((p) => (
                        <option key={p}>{p}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Chế độ
                    <select
                      aria-label="Chế độ đối chiếu"
                      value={mode}
                      onChange={(e) => setMode(e.target.value as typeof mode)}
                    >
                      <option value="approved">Số đã duyệt</option>
                      <option value="preview">Xem thử số hiện có</option>
                    </select>
                  </label>
                  {(
                    [
                      ["before", "Bản trước"],
                      ["after", "Bản sau"],
                    ] as const
                  ).map(([side, label]) => (
                    <label key={label}>
                      {label}
                      <select
                        aria-label={label}
                        value={pair[side]}
                        onChange={(e) =>
                          setPair({ ...pair, [side]: e.target.value })
                        }
                      >
                        <option value="">Chọn phiên bản</option>
                        {versions.map((r) => (
                          <option key={r.run_id} value={r.run_id}>
                            #{r.run_id} · {r.created_at.slice(0, 10)} ·{" "}
                            {r.counts.approved}/{r.counts.total} đã duyệt
                          </option>
                        ))}
                      </select>
                    </label>
                  ))}
                </div>
                {versions.length < 2 && (
                  <p>
                    Cần hai bản SSC cùng kỳ để đối chiếu. Dữ liệu hiện có được
                    giữ nguyên.
                  </p>
                )}
                {before && before === after && (
                  <p>Chọn hai bản khác nhau để đối chiếu.</p>
                )}
                {comparisonError && (
                  <p className="error" role="alert">
                    {comparisonError}
                  </p>
                )}
                {comparison && (
                  <>
                    <p>
                      {comparison.source_changed
                        ? "Nội dung nguồn lưu khác nhau; có thể khác ở bảng hoặc thông tin ngữ cảnh."
                        : "Cùng nội dung nguồn lưu; các lượt xử lý hoặc quyết định duyệt có thể khác nhau."}
                    </p>
                    <div className="table-scroll">
                      <table>
                        <thead>
                          <tr>
                            <th>Chỉ tiêu · đồng</th>
                            <th>Bản #{comparison.before.run_id}</th>
                            <th>Bản #{comparison.after.run_id}</th>
                            <th>Chênh lệch sau − trước</th>
                          </tr>
                        </thead>
                        <tbody>
                          {comparison.rows.map((row) => (
                            <tr key={row.code}>
                              <th>{row.label}</th>
                              <td>{cell(row.before)}</td>
                              <td>{cell(row.after)}</td>
                              <td>{cell(row.delta)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <p>{comparison.limitation}</p>
                  </>
                )}
                <div className="analysis-actions">
                  {[before, after]
                    .filter((id, i, ids) => id && ids.indexOf(id) === i)
                    .map((id) => {
                      const report = versions.find(
                        (r) => r.run_id === Number(id),
                      );
                      return (
                        report && (
                          <div className="analysis-actions" key={id}>
                            <button
                              className="text-button"
                              onClick={() => onOpen(report.run_id)}
                            >
                              Xem nguồn bản #{id}
                            </button>
                            <button
                              className="button"
                              disabled={!isSscReport(report)}
                              title={
                                !isSscReport(report)
                                  ? "Phân tích chính dùng bảng SSC đã xác minh."
                                  : undefined
                              }
                              onClick={() => onAnalyze(report)}
                            >
                              Phân tích bản #{id}
                            </button>
                          </div>
                        )
                      );
                    })}
                </div>
              </>
            )}
          </section>
        </>
      )}
    </div>
  );
}

/** Một dòng "cần xem" dưới mỗi doanh nghiệp; mỗi ý dẫn tới tab tương ứng bên dưới. */
function CompanyDigest({
  digest,
}: {
  digest: ReturnType<typeof companyDigest>;
}) {
  const { newDisclosures, comparableYears, nextEvent } = digest;
  const items = [
    newDisclosures > 0 && `${newDisclosures} công bố mới ghi nhận`,
    comparableYears.length > 0 &&
      `Năm ${comparableYears.join(", ")} có nhiều phiên bản để đối chiếu`,
    nextEvent &&
      `${nextEvent.label} ${date(nextEvent.date)}${
        nextEvent.profit_years.length
          ? ` (lợi nhuận ${nextEvent.profit_years.join(", ")})`
          : ""
      }`,
  ].filter(Boolean);
  return (
    <ul className="watch-digest">
      {items.length ? (
        items.map((item) => <li key={String(item)}>{item}</li>)
      ) : (
        <li className="support-text">
          Không có tin mới, bản cần đối chiếu hay mốc quyền sắp tới.
        </li>
      )}
    </ul>
  );
}
