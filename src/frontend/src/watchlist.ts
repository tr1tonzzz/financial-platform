import type { ReportSummary } from "./types";
import type { AnalysisValue } from "./analytics";

type Disclosure = {
  record_id: string;
  ticker: string;
  company_name: string;
  report_type: string;
  summary: string;
  published_at: string;
  section: string | null;
  catalog_url: string;
  newly_observed: boolean;
};
type WatchedCompany = {
  ticker: string;
  company_name: string;
  created_at: string;
  dividend_collection_id: number | null;
  dividend_as_of: string | null;
  disclosures: {
    observation_id: number | null;
    observed_at: string | null;
    previous_observed_at: string | null;
    latest_attempt_at: string | null;
    status: string;
    baseline: boolean;
    requested_sections: (string | null)[];
    records: Disclosure[];
    new_count: number;
    not_seen_count: number;
    errors: { section: string | null; reason: string }[];
  };
};
type WatchEvent = {
  id: string;
  ticker: string;
  collection_id: number;
  notice_id: string;
  kind: string;
  date: string;
  label: string;
  title: string;
  status: string;
  review_status: string;
  source: { url: string; sha256: string; provider?: string };
  amendment_sources: { url: string; sha256: string }[];
  profit_years: number[];
  meeting_record_only: boolean;
  pending_amendments: string[];
  original_date?: string | null;
  as_of: string;
};
export type WatchWorkspace = {
  companies: WatchedCompany[];
  events: WatchEvent[];
  reports: ReportSummary[];
};
export type VersionComparison = {
  ticker: string;
  year: number;
  mode: string;
  before: {
    run_id: number;
    sha256: string;
    published_at: string;
    created_at: string;
    dataset_approved: boolean;
  };
  after: {
    run_id: number;
    sha256: string;
    published_at: string;
    created_at: string;
    dataset_approved: boolean;
  };
  rows: {
    code: string;
    label: string;
    before: AnalysisValue;
    after: AnalysisValue;
    delta: AnalysisValue;
    changed: boolean;
  }[];
  source_changed: boolean;
  limitation: string;
};

/** Chỉ mốc có ngày nguồn mới xuất hiện trên lịch; hủy/sửa vẫn xem được khi chọn. */
export function filterEvents(
  events: WatchEvent[],
  ticker: string,
  start: string,
  end: string,
  showCanceled: boolean,
) {
  return events.filter(
    (event) =>
      (!ticker || event.ticker === ticker) &&
      (!start || event.date >= start) &&
      (!end || event.date <= end) &&
      (showCanceled || event.status !== "canceled"),
  );
}
export function disclosureCanCollect(record: Disclosure) {
  return (
    /^Báo cáo tài chính hợp nhất\s*(?:-\s*)?năm(?:\s+20\d{2})?$/i.test(
      record.report_type,
    ) || /^Báo cáo tài chính năm\s+20\d{2}$/i.test(record.report_type)
  );
}

/**
 * Tóm tắt điều cần xem của một doanh nghiệp, chỉ từ dữ liệu trang đã tải: tin mới ghi nhận
 * giữa hai lần đọc đủ, các năm có từ hai bản để đối chiếu và mốc quyền gần nhất từ hôm nay
 * (`today` dạng YYYY-MM-DD, bỏ sự kiện đã hủy). Không suy luận bản nào thay thế bản nào.
 */
export function companyDigest(
  company: WatchedCompany,
  events: WatchEvent[],
  reports: Pick<ReportSummary, "ticker" | "fiscal_year">[],
  today: string,
) {
  const counts = new Map<number, number>();
  for (const r of reports)
    if (r.ticker === company.ticker)
      counts.set(r.fiscal_year, (counts.get(r.fiscal_year) ?? 0) + 1);
  return {
    newDisclosures: company.disclosures.new_count,
    comparableYears: [...counts]
      .filter(([, n]) => n > 1)
      .map(([year]) => year)
      .sort(),
    nextEvent:
      filterEvents(events, company.ticker, today, "", false)[0] ?? null,
  };
}

/** Danh sách đã sắp theo thời gian; chỉ đặt lại phía không còn bản hợp lệ. */
export function retainVersionPair(
  versions: Pick<ReportSummary, "run_id">[],
  pair: { before: string; after: string },
) {
  const ids = versions.map((r) => String(r.run_id));
  const keptAfter = ids.includes(pair.after) ? pair.after : "";
  const before = ids.includes(pair.before)
    ? pair.before
    : ids.find((id) => id !== keptAfter) || "";
  const after =
    keptAfter || [...ids].reverse().find((id) => id !== before) || "";
  return { before, after };
}

export const watchReasons: Record<string, string> = {
  incomplete_catalog: "Chưa xác nhận đủ các trang hoặc có tin bị lặp",
  catalog_filter_mismatch: "Nguồn trả doanh nghiệp khác mã đã chọn",
  catalog_limit: "Danh mục vượt số trang đang hỗ trợ",
  unresolved_pagination: "Chưa xác định đủ số trang danh mục",
  ssc_http_error: "SSC trả lỗi khi đọc danh mục",
  TimeoutError: "Nguồn phản hồi quá thời gian chờ",
  Error: "Chưa đọc xong phản hồi từ SSC",
};
