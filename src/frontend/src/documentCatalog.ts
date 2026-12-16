import type { ReportSummary } from "./types";

export type DocumentKind = "financial" | "dividend";
export type DividendCollectionSummary = {
  id: number;
  ticker: string;
  start_year: number;
  end_year: number;
  notice_count: number;
  created_at: string;
  review_status: string;
};
export type DocumentRow = {
  key: string;
  kind: DocumentKind;
  ticker: string;
  company: string;
  startYear: number;
  endYear: number;
  updatedAt: string;
  status: string;
  report?: ReportSummary;
  collection?: DividendCollectionSummary;
};
export const dividendScopeKey = (c: DividendCollectionSummary) =>
  `dividend:${c.ticker}:${c.start_year}:${c.end_year}`;

/** Chọn một lần thu hiện hành cho cùng công ty/khoảng kỳ; không gộp số, nguồn hay quyết định duyệt. */
export function buildDocumentRows(
  reports: ReportSummary[],
  collections: DividendCollectionSummary[],
): DocumentRow[] {
  const latest = new Map<string, DividendCollectionSummary>();
  for (const entry of collections) {
    const key = dividendScopeKey(entry);
    const previous = latest.get(key);
    if (!previous || entry.id > previous.id) latest.set(key, entry);
  }
  const financial: DocumentRow[] = reports.map((r) => ({
    key: `financial:${r.run_id}`,
    kind: "financial",
    ticker: r.ticker,
    company: r.company_name || r.ticker,
    startYear: r.fiscal_year,
    endYear: r.fiscal_year,
    updatedAt: r.created_at,
    status:
      r.dataset_approved || r.review_status === "approved"
        ? "approved"
        : r.counts.rejected > 0
          ? "rejected"
          : "pending_review",
    report: r,
  }));
  const dividends: DocumentRow[] = [...latest.values()].map((c) => ({
    key: dividendScopeKey(c),
    kind: "dividend",
    ticker: c.ticker,
    company:
      reports.find((r) => r.ticker === c.ticker)?.company_name || c.ticker,
    startYear: c.start_year,
    endYear: c.end_year,
    updatedAt: c.created_at,
    status: c.review_status,
    collection: c,
  }));
  return [...financial, ...dividends].sort(
    (a, b) =>
      a.ticker.localeCompare(b.ticker) ||
      b.endYear - a.endYear ||
      b.updatedAt.localeCompare(a.updatedAt),
  );
}

export function filterDocumentRows(
  rows: DocumentRow[],
  filters: {
    ticker: string;
    year: string;
    kind: DocumentKind | "";
    status: string;
    query: string;
  },
): DocumentRow[] {
  return rows.filter(
    (r) =>
      (!filters.ticker || filters.ticker === r.ticker) &&
      (!filters.year ||
        (r.startYear <= Number(filters.year) &&
          Number(filters.year) <= r.endYear)) &&
      (!filters.kind || filters.kind === r.kind) &&
      (!filters.status || filters.status === r.status) &&
      `${r.ticker} ${r.company}`
        .toLocaleLowerCase("vi")
        .includes(filters.query.trim().toLocaleLowerCase("vi")),
  );
}
