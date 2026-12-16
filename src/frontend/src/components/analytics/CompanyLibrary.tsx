import type { ReportSummary } from "../../types";

/** Danh sách doanh nghiệp có dữ liệu để bắt đầu phân tích bằng một lần bấm. */
export function CompanyLibrary({
  companies,
  reports,
  onChoose,
}: {
  companies: { ticker: string; name: string }[];
  reports: ReportSummary[];
  onChoose: (ticker: string) => void;
}) {
  return (
    <section
      className="issuer-library"
      aria-label="Doanh nghiệp có dữ liệu phân tích"
    >
      <div className="issuer-library-heading">
        <div>
          <h2>Doanh nghiệp có dữ liệu</h2>
        </div>
        <span className="count">{companies.length} doanh nghiệp</span>
      </div>
      <p>Chọn doanh nghiệp để xem xu hướng tài chính, ROE và dòng tiền.</p>
      <div className="issuer-grid">
        {companies.map(({ ticker, name }) => {
          const years = [
            ...new Set(
              reports
                .filter((report) => report.ticker === ticker)
                .map((report) => report.fiscal_year),
            ),
          ].sort((a, b) => a - b);
          return (
            <button
              key={ticker}
              className="issuer-option"
              onClick={() => {
                onChoose(ticker);
                // Thẻ ở cuối danh sách sẽ biến mất khi có kết quả;
                // trả về đầu trang để người dùng đọc được bối cảnh mới.
                requestAnimationFrame(() =>
                  window.scrollTo({ top: 0, behavior: "instant" }),
                );
              }}
              aria-label={`Phân tích ${ticker}`}
            >
              <span className="issuer-option-top">
                <strong>{ticker}</strong>
              </span>
              <span className="issuer-name">{name}</span>
              <span className="issuer-coverage">
                {years.join(" · ")}
                <span>BCTC hợp nhất</span>
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
