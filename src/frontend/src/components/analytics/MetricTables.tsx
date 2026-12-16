import type { AnalysisResult } from "../../analytics";
import { Cell, Movement, pointValue } from "./values";

function RowLabel({
  code,
  label,
  result,
}: {
  code: string;
  label: string;
  result: AnalysisResult;
}) {
  // Số tiền (chỉ tiêu nền, doanh thu, lợi nhuận gộp) ghi đơn vị cạnh tên; tỷ số có đơn vị trong ô.
  const money =
    code in result.metric_labels ||
    result.series[0].points[0].ratios[code]?.unit === "VND";
  return (
    <th>
      {label}
      {money && <span className="row-unit">tỷ đồng</span>}
    </th>
  );
}

/** Bảng chỉ tiêu theo năm của một doanh nghiệp, kèm biến động so với năm liền trước. */
export function YearTable({
  result,
  labels,
}: {
  result: AnalysisResult;
  labels: Record<string, string>;
}) {
  return (
    <section className="panel analysis-section">
      <h2>Chỉ tiêu, biến động và cơ cấu theo năm</h2>
      <p className="support-text">
        Δ là chênh lệch so với năm liền trước, chỉ hiện khi đủ hai năm. Tăng
        trưởng (%) chỉ tính khi nền lớn hơn 0; không tính vượt năm thiếu.
      </p>
      <div
        className="analysis-table-scroll analysis-overview-table"
        tabIndex={0}
        role="region"
        aria-label="Bảng chỉ tiêu theo năm"
      >
        <table className="analysis-table">
          <thead>
            <tr>
              <th>Chỉ tiêu</th>
              {result.years.map((y) => (
                <th key={y}>{y}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Object.entries(labels).map(([code, label]) => (
              <tr key={code}>
                <RowLabel code={code} label={label} result={result} />
                {result.series[0].points.map((p) => {
                  const unit = p.ratios[code]?.unit || "VND";
                  return (
                    <td key={p.year}>
                      <Cell value={pointValue(p, code)} unit={unit} />
                      {p.changes[code] && (
                        <Movement change={p.changes[code]} unit={unit} />
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** Bảng so sánh các doanh nghiệp trong cùng một năm, chênh lệch theo doanh nghiệp mốc và trung vị nhóm. */
export function ComparisonTable({
  result,
  labels,
  year,
  onYearChange,
}: {
  result: AnalysisResult;
  labels: Record<string, string>;
  year: number;
  onYearChange: (year: string) => void;
}) {
  const comparison = result.comparisons.find((c) => c.year === year);
  return (
    <section className="panel analysis-section">
      <div className="analysis-actions">
        <h2>So sánh cùng năm</h2>
        <label>
          Năm bảng
          <select
            aria-label="Năm so sánh"
            value={year}
            onChange={(e) => onYearChange(e.target.value)}
          >
            {result.years.map((y) => (
              <option key={y}>{y}</option>
            ))}
          </select>
        </label>
      </div>
      <p className="support-text">
        Chênh lệch và % tính theo mốc {result.baseline}. Chênh lệch của tỷ lệ
        phần trăm có đơn vị điểm %. Trung vị thuộc nhóm tự chọn, không đại diện
        ngành.
      </p>
      <div
        className="analysis-table-scroll analysis-overview-table"
        tabIndex={0}
        role="region"
        aria-label="Bảng so sánh doanh nghiệp"
      >
        <table className="analysis-table">
          <thead>
            <tr>
              <th>Chỉ tiêu</th>
              {result.series.map((s) => (
                <th key={s.ticker}>
                  {s.ticker}
                  {s.ticker === result.baseline && (
                    <span className="analysis-baseline">Mốc</span>
                  )}
                  <small className="analysis-reason">{s.company_name}</small>
                </th>
              ))}
              <th>Trung vị nhóm</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(labels).map(([code, label]) => {
              const item = comparison?.items[code];
              return (
                <tr key={code}>
                  <RowLabel code={code} label={label} result={result} />
                  {result.series.map((s) => {
                    const p = s.points.find((p) => p.year === year)!;
                    const unit = p.ratios[code]?.unit || "VND";
                    return (
                      <td key={s.ticker}>
                        <Cell value={pointValue(p, code)} unit={unit} />
                        {item && s.ticker !== result.baseline && (
                          <Movement
                            change={item.differences[s.ticker]}
                            unit={unit}
                          />
                        )}
                      </td>
                    );
                  })}
                  <td>
                    {item && (
                      <>
                        <Cell
                          value={item.median}
                          unit={
                            result.series[0].points[0].ratios[code]?.unit ||
                            "VND"
                          }
                        />
                        <small
                          className="analysis-reason"
                          title={item.sample_tickers.join(", ")}
                        >
                          {item.sample_count}/{item.sample_total} doanh nghiệp
                          đủ dữ liệu
                        </small>
                      </>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
