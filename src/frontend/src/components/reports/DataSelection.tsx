import { ChevronDown } from "lucide-react";
import { date } from "../../display";
import { sourceName } from "../../formatting";
import { reportCompanies, reportReviewLabel } from "../../reportSelection";
import type { ReportSummary } from "../../types";

/** Bộ chọn doanh nghiệp, năm và bản dữ liệu ở trang khai thác dữ liệu. */
export function DataSelection({
  reports,
  matching,
  ticker,
  year,
  years,
  selected,
  loading,
  hasResult,
  onFilter,
  onOpenData,
}: {
  reports: ReportSummary[];
  /** Các bản thuộc bộ lọc doanh nghiệp/năm hiện tại. */
  matching: ReportSummary[];
  ticker: string;
  year: string;
  years: number[];
  selected: number | null;
  loading: boolean;
  hasResult: boolean;
  onFilter: (ticker: string, year: string) => void;
  onOpenData: (runId: number) => void;
}) {
  return (
    <section
      id="data-selection"
      className="filters"
      aria-label="Lọc bộ dữ liệu"
      aria-busy={loading}
    >
      <label>
        Doanh nghiệp
        <div className="select-wrap">
          <select
            aria-label="Doanh nghiệp khai thác"
            value={ticker}
            disabled={loading}
            onChange={(e) => onFilter(e.target.value, year)}
          >
            <option value="">Tất cả doanh nghiệp</option>
            {reportCompanies(reports).map((c) => (
              <option key={c.ticker} value={c.ticker}>
                {c.ticker} · {c.name}
              </option>
            ))}
          </select>
          <ChevronDown size={15} />
        </div>
      </label>
      <label>
        Năm báo cáo
        <div className="select-wrap">
          <select
            aria-label="Năm báo cáo khai thác"
            value={year}
            disabled={loading}
            onChange={(e) => onFilter(ticker, e.target.value)}
          >
            <option value="">Tất cả năm</option>
            {years.map((y) => (
              <option key={y} value={y}>
                {y}
                {!reports.some(
                  (r) =>
                    (!ticker || r.ticker === ticker) && r.fiscal_year === y,
                )
                  ? " · chưa có dữ liệu"
                  : ""}
              </option>
            ))}
          </select>
          <ChevronDown size={15} />
        </div>
      </label>
      <label>
        Bản dữ liệu
        <div className="select-wrap">
          <select
            aria-label="Bản dữ liệu"
            value={selected ?? ""}
            disabled={loading || !matching.length}
            onChange={(e) => onOpenData(Number(e.target.value))}
          >
            <option value="" disabled>
              {matching.length ? "Chọn bản dữ liệu" : "Chưa có bản phù hợp"}
            </option>
            {matching.map((r) => (
              <option key={r.run_id} value={r.run_id}>
                {r.ticker} · {r.fiscal_year} · #{r.run_id} ·{" "}
                {sourceName(r.pipeline)} · {reportReviewLabel(r)} ·{" "}
                {date(r.created_at)}
              </option>
            ))}
          </select>
          <ChevronDown size={15} />
        </div>
      </label>
      <div className="data-filter-actions">
        <button
          className="text-button"
          disabled={!ticker && !year}
          onClick={() => onFilter("", "")}
        >
          Bỏ bộ lọc
        </button>
        {hasResult && (
          <a className="text-button" href="#data-results">
            Xem số liệu{" "}
          </a>
        )}
      </div>
    </section>
  );
}
