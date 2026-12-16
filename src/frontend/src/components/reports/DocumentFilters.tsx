import { ChevronDown, Search } from "lucide-react";
import { Stat } from "../Stat";
import type { DocumentKind, DocumentRow } from "../../documentCatalog";

/** Số đếm và bộ lọc của danh mục báo cáo (BCTC và quyền, cổ tức) ở tab Báo cáo. */
export function DocumentFilters({
  rows,
  ticker,
  year,
  kind,
  status,
  query,
  dividendError,
  onTicker,
  onYear,
  onKind,
  onStatus,
  onQuery,
}: {
  rows: DocumentRow[];
  ticker: string;
  year: string;
  kind: DocumentKind | "";
  status: string;
  query: string;
  dividendError: string;
  onTicker: (value: string) => void;
  onYear: (value: string) => void;
  onKind: (value: DocumentKind | "") => void;
  onStatus: (value: string) => void;
  onQuery: (value: string) => void;
}) {
  const companies = [...new Map(rows.map((r) => [r.ticker, r.company]))];
  // Báo cáo cổ tức phủ nhiều năm: liệt kê mọi năm trong khoảng để lọc được theo từng năm.
  const years = [
    ...new Set(
      rows.flatMap((r) =>
        Array.from(
          { length: r.endYear - r.startYear + 1 },
          (_, i) => r.startYear + i,
        ),
      ),
    ),
  ].sort((a, b) => b - a);
  return (
    <>
      <div className="stats document-stats">
        <Stat
          label="Doanh nghiệp"
          value={String(companies.length)}
          note="Có báo cáo trong kho"
        />
        <Stat
          label="Báo cáo"
          value={String(rows.length)}
          note="BCTC và quyền, cổ tức"
        />
        <Stat
          label="Chờ duyệt"
          value={String(
            rows.filter((r) => r.status === "pending_review").length,
          )}
          note="Theo bản hiện hành đang hiển thị"
        />
      </div>
      <section className="filters document-filters" aria-label="Lọc báo cáo">
        <label>
          Doanh nghiệp
          <div className="select-wrap">
            <select
              aria-label="Lọc doanh nghiệp"
              value={ticker}
              onChange={(e) => onTicker(e.target.value)}
            >
              <option value="">Tất cả doanh nghiệp</option>
              {companies.map(([t, n]) => (
                <option key={t} value={t}>
                  {t} · {n}
                </option>
              ))}
            </select>
            <ChevronDown size={15} />
          </div>
        </label>
        <label>
          Năm
          <div className="select-wrap">
            <select
              aria-label="Lọc năm báo cáo"
              value={year}
              onChange={(e) => onYear(e.target.value)}
            >
              <option value="">Tất cả năm</option>
              {years.map((y) => (
                <option key={y}>{y}</option>
              ))}
            </select>
            <ChevronDown size={15} />
          </div>
        </label>
        <label>
          Loại báo cáo
          <div className="select-wrap">
            <select
              aria-label="Lọc loại báo cáo"
              value={kind}
              onChange={(e) => onKind(e.target.value as DocumentKind | "")}
            >
              <option value="">Tất cả loại báo cáo</option>
              <option value="financial">Báo cáo tài chính</option>
              <option value="dividend">Quyền và cổ tức</option>
            </select>
            <ChevronDown size={15} />
          </div>
        </label>
        <label>
          Trạng thái
          <div className="select-wrap">
            <select
              aria-label="Lọc trạng thái báo cáo"
              value={status}
              onChange={(e) => onStatus(e.target.value)}
            >
              <option value="">Tất cả trạng thái</option>
              <option value="pending_review">Chờ duyệt</option>
              <option value="approved">Đã duyệt</option>
              <option value="rejected">Đã từ chối</option>
            </select>
            <ChevronDown size={15} />
          </div>
        </label>
        <label className="search-label">
          Tìm doanh nghiệp
          <div className="search">
            <Search size={16} />
            <input
              aria-label="Tìm doanh nghiệp"
              value={query}
              placeholder="Mã hoặc tên doanh nghiệp"
              onChange={(e) => onQuery(e.target.value)}
            />
          </div>
        </label>
      </section>
      {dividendError && (
        <p role="alert">Chưa tải được tài liệu cổ tức: {dividendError}</p>
      )}
    </>
  );
}
