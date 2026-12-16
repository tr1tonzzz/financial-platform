import type { ReportSummary } from "./types";

/** Hợp đồng nguồn của luồng phân tích chính; bản PDF vẫn được đọc để đối chiếu. */
export function isSscReport(
  report: Pick<
    ReportSummary,
    "scope" | "pipeline" | "context_status" | "dataset_approved"
  >,
) {
  return (
    report.scope === "consolidated" &&
    ((report.pipeline === "ssc_html_statements_v1" &&
      report.context_status === "verified_ssc_form") ||
      (report.pipeline === "rdp_json_statements_v1" &&
        report.dataset_approved === true))
  );
}

/** Số chỉ tiêu đích do backend khai báo; thiếu metadata không đồng nghĩa đã đủ. */
export function coreMetricsApproved(report: Pick<ReportSummary, "counts">) {
  return (
    report.counts.total > 0 && report.counts.approved === report.counts.total
  );
}

/** Năm lấy từ dữ liệu thực: sổ cổ tức vẫn có năm dù chưa thu được BCTC. */
export function dividendAvailableYears(
  reports: ReportSummary[],
  ticker: string,
  collection?: { ticker: string; start_year: number; end_year: number },
): number[] {
  const years = new Set(
    reports
      .filter((r) => r.ticker === ticker && r.scope === "consolidated")
      .map((r) => r.fiscal_year),
  );
  if (collection?.ticker === ticker)
    for (let year = collection.start_year; year <= collection.end_year; year++)
      years.add(year);
  return [...years].sort((a, b) => a - b);
}

export function reportCompanies(reports: ReportSummary[]) {
  const companies = new Map<string, string>();
  for (const report of reports) {
    if (!companies.has(report.ticker))
      companies.set(report.ticker, report.company_name || report.ticker);
  }
  return [...companies].map(([ticker, name]) => ({ ticker, name }));
}

/** Nới bộ lọc không làm mất phiên bản đang đọc; bộ lọc rỗng không lấy báo cáo ngoài phạm vi. */
export function reportForFilters(
  reports: ReportSummary[],
  selected: number | null,
  ticker: string,
  year: string,
): number | null {
  const matches = reports.filter(
    (r) =>
      (!ticker || r.ticker === ticker) &&
      (!year || String(r.fiscal_year) === year),
  );
  return matches.some((r) => r.run_id === selected)
    ? selected
    : (matches[0]?.run_id ?? null);
}

export function reportReviewLabel(report: ReportSummary): string {
  if (report.dataset_approved) return "Bộ bảng đã duyệt";
  if (report.review_status === "rejected") return "Đã từ chối";
  return `${report.counts.approved}/${report.counts.total} chỉ tiêu nền đã duyệt`;
}

type ReportPeriod = {
  ticker: string;
  year: number;
  options: ReportSummary[];
};
export function reportPeriods(
  reports: ReportSummary[],
  tickers: string[],
  start = "",
  end = "",
): ReportPeriod[] {
  return tickers.filter(Boolean).flatMap((t) =>
    [
      ...new Set(
        reports
          .filter((r) => r.ticker === t && r.scope === "consolidated")
          .map((r) => r.fiscal_year),
      ),
    ]
      .filter(
        (year) =>
          (!start || year >= Number(start)) && (!end || year <= Number(end)),
      )
      .sort((a, b) => a - b)
      .map((year) => ({
        ticker: t,
        year,
        options: reports
          .filter(
            (r) =>
              r.ticker === t &&
              r.fiscal_year === year &&
              r.scope === "consolidated",
          )
          // Một thứ tự duy nhất cho Phân tích, Cổ tức và trang doanh nghiệp,
          // để cùng doanh nghiệp–năm không ra hai bản mặc định khác nhau.
          .sort(
            (a, b) =>
              Number(b.dataset_approved === true) -
                Number(a.dataset_approved === true) ||
              Number(coreMetricsApproved(b)) - Number(coreMetricsApproved(a)) ||
              Number(b.pipeline === "ssc_html_statements_v1") -
                Number(a.pipeline === "ssc_html_statements_v1") ||
              b.created_at.localeCompare(a.created_at) ||
              b.run_id - a.run_id,
          ),
      })),
  );
}

export type YearCoverage = {
  year: number;
  /** Bản trang Phân tích chọn mặc định; null khi năm chưa có bảng SSC dùng được. */
  analysis: ReportSummary | null;
  /** Bản RDP chưa duyệt có thể trở thành nguồn phân tích sau khi người vận hành đối chiếu. */
  awaiting: ReportSummary | null;
  /** Bản mới nhất của năm, để mở khi chưa có bản nào dùng được. */
  latest: ReportSummary;
  state: "approved" | "core_only" | "preview_only" | "unavailable";
};

/** Mỗi năm có dùng được cho phân tích đã duyệt không, theo đúng thứ tự chọn bản của trang Phân tích. */
export function analysisCoverage(
  reports: ReportSummary[],
  ticker: string,
): YearCoverage[] {
  const analysis = new Map(
    reportPeriods(reports.filter(isSscReport), [ticker]).map((row) => [
      row.year,
      row.options[0] ?? null,
    ]),
  );
  return reportPeriods(reports, [ticker])
    .reverse()
    .map(({ year, options }) => {
      const used = analysis.get(year) ?? null;
      return {
        year,
        analysis: used,
        awaiting:
          options.find(
            (r) => r.pipeline === "rdp_json_statements_v1" && !isSscReport(r),
          ) ?? null,
        latest: options.reduce((a, b) => (b.created_at > a.created_at ? b : a)),
        state: !used
          ? "unavailable"
          : used.dataset_approved
            ? "approved"
            : coreMetricsApproved(used)
              ? "core_only"
              : "preview_only",
      };
    });
}

/** Đổi nhóm chọn chỉ bỏ mốc/phiên bản không còn thuộc doanh nghiệp đang chọn. */
export function retainAnalysisSelection(
  tickers: string[],
  baseline: string,
  versions: Record<string, number>,
) {
  const selected = new Set(tickers.filter(Boolean));
  return {
    baseline: selected.has(baseline) ? baseline : tickers.find(Boolean) || "",
    versions: Object.fromEntries(
      Object.entries(versions).filter(([key]) =>
        selected.has(key.split(":")[0]),
      ),
    ),
  };
}
export const periodKey = (row: ReportPeriod) => `${row.ticker}:${row.year}`;
export function selectedReport(
  row: ReportPeriod,
  overrides: Record<string, number>,
): number {
  // Bộ bảng đã duyệt trước, rồi đủ chỉ tiêu đích, rồi bản mới; không ghép số từ nhiều bản.
  const explicit = overrides[periodKey(row)];
  if (explicit === undefined) return row.options[0]?.run_id ?? 0;
  // Bản đã xóa hoặc thuộc nguồn/kỳ khác phải chọn lại; không âm thầm đổi số đầu vào.
  return row.options.some((report) => report.run_id === explicit)
    ? explicit
    : 0;
}

/** Chọn đúng một quan sát; chọn bản cũ đã duyệt không cấp quyền cho bản mới. */
export function selectDividendCollection<
  T extends {
    id: number;
    ticker: string;
    review_status: string;
    start_year?: number;
    end_year?: number;
  },
>(
  collections: T[],
  ticker: string,
  mode: "approved" | "preview",
  overrides: Record<string, number>,
  years: number[] = [],
): T | undefined {
  const versions = collections
    .filter((c) => c.ticker === ticker)
    .sort((a, b) => b.id - a.id);
  const covering = versions.filter((v) =>
    years.every(
      (year) =>
        year >= (v.start_year ?? Infinity) && year <= (v.end_year ?? -Infinity),
    ),
  );
  const candidates = covering.length ? covering : versions;
  return (
    versions.find((c) => c.id === overrides[ticker]) ??
    // Chế độ đã duyệt: lần thu mới chờ duyệt (dù phủ thêm năm) không che bộ
    // đã duyệt; năm ngoài bộ đó hiện là ngoài phạm vi thay vì mất cả lịch sử.
    (mode === "approved"
      ? (candidates.find((c) => c.review_status === "approved") ??
        versions.find((c) => c.review_status === "approved"))
      : undefined) ??
    candidates[0]
  );
}
