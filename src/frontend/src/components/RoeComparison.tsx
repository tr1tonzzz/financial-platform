import { useState } from "react";
import { analysisReasons, type RoeComparisonResult } from "../analytics";
import {
  AnalysisValueView as Value,
  formatAnalysisValue as formatted,
  StatementEvidence,
} from "./AnalysisEvidence";

export function RoeComparison({
  data,
  year,
  onYearChange,
  onOpen,
}: {
  data: RoeComparisonResult;
  year: number;
  onYearChange: (year: string) => void;
  onOpen: (run: number) => void;
}) {
  const [targetTicker, setTargetTicker] = useState("");
  const [factorCode, setFactorCode] = useState("");
  const period =
    data.periods.find((p) => p.year === year) || data.periods.at(-1);
  if (!period) return null;
  const pair =
    period.comparisons.find((p) => p.ticker === targetTicker) ||
    period.comparisons[0];
  const factor =
    data.factors.find((f) => f.code === factorCode) || data.factors[0];
  const involved = pair
    ? period.profiles.filter(
        (p) => p.ticker === pair.baseline || p.ticker === pair.ticker,
      )
    : [];
  const contributions = pair
    ? data.factors.map((f) => ({ ...f, cell: pair.contributions[f.code] }))
    : [];
  // Chuyển sang Number chỉ để đặt tọa độ; toàn bộ giá trị và phép tính do API trả về.
  const numbers = contributions.flatMap(({ cell }) =>
    cell.value === null ? [] : [Number(cell.value)],
  );
  const lo = Math.min(0, ...numbers),
    hi = Math.max(0, ...numbers),
    span = hi - lo || 1;
  return (
    <section
      className="panel analysis-section roe-comparison"
      aria-label="Phân rã chênh lệch ROE"
    >
      <div className="analysis-actions">
        <div>
          <h2>Phân rã chênh lệch ROE</h2>
          <p>
            Biên lợi nhuận × Vòng quay tài sản × Hệ số tài sản/vốn chủ sở hữu
          </p>
        </div>
        <label>
          Năm phân rã
          <select
            aria-label="Năm phân rã ROE"
            value={period.year}
            onChange={(e) => onYearChange(e.target.value)}
          >
            {data.periods.map((p) => (
              <option key={p.year}>{p.year}</option>
            ))}
          </select>
        </label>
      </div>
      <p className="support-text">
        ROE dùng LNST và vốn chủ sở hữu hợp nhất, bao gồm lợi ích không kiểm
        soát. Bình quân lấy đầu–cuối năm. Chênh lệch có đơn vị điểm %, không
        phải tăng trưởng %.
      </p>
      <div
        className="analysis-table-scroll"
        tabIndex={0}
        role="region"
        aria-label="Bảng ROE các doanh nghiệp"
      >
        <table className="analysis-table roe-summary-table">
          <thead>
            <tr>
              <th>Thành phần</th>
              {period.profiles.map((p) => (
                <th key={p.ticker}>{p.ticker}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <th>ROE hợp nhất</th>
              {period.profiles.map((p) => (
                <td key={p.ticker}>
                  <Value cell={p.roe} />
                </td>
              ))}
            </tr>
            {data.factors.map((f) => (
              <tr key={f.code}>
                <th>{f.label}</th>
                {period.profiles.map((p) => (
                  <td key={p.ticker}>
                    <Value cell={p.factors[f.code]} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pair && (
        <>
          <div className="analysis-actions">
            <h3>
              {pair.ticker} so với mốc {pair.baseline}
            </h3>
            {period.comparisons.length > 1 && (
              <label>
                Doanh nghiệp đối chiếu
                <select
                  aria-label="Doanh nghiệp phân rã ROE"
                  value={pair.ticker}
                  onChange={(e) => setTargetTicker(e.target.value)}
                >
                  {period.comparisons.map((p) => (
                    <option key={p.ticker}>{p.ticker}</option>
                  ))}
                </select>
              </label>
            )}
          </div>
          <p className="roe-difference">
            Chênh lệch ROE:{" "}
            <strong>
              <Value cell={pair.difference} signed />
            </strong>
          </p>
          {pair.status === "unavailable" ? (
            <div role="status" className="notice">
              <p>Chưa đủ đầu vào hợp lệ để phân bổ chênh lệch ROE.</p>
              {involved
                .filter((p) => p.blockers.length)
                .map((p) => (
                  <div key={p.ticker}>
                    <strong>{p.ticker}</strong>
                    <ul>
                      {p.blockers
                        .filter((b) => b.input in p.inputs)
                        .map((b) => (
                          <li key={b.input}>
                            {b.label}:{" "}
                            {analysisReasons[b.reason] ||
                              "Chưa đủ dữ liệu hợp lệ"}
                          </li>
                        ))}
                      {!p.blockers.some((b) => b.input in p.inputs) &&
                        p.blockers.map((b) => (
                          <li key={b.input}>
                            {b.label}:{" "}
                            {analysisReasons[b.reason] ||
                              "Chưa đủ dữ liệu hợp lệ"}
                          </li>
                        ))}
                    </ul>
                  </div>
                ))}
            </div>
          ) : (
            <>
              <figure className="roe-contributions">
                <figcaption>
                  Đóng góp vào chênh lệch · Dương làm ROE cao hơn mốc, âm làm
                  ROE thấp hơn mốc. Chọn một yếu tố để xem phép tính.
                </figcaption>
                {contributions.map(({ code, label, cell }) => {
                  const value = Number(cell.value);
                  return (
                    <button
                      key={code}
                      className="roe-contribution"
                      aria-pressed={factor?.code === code}
                      aria-label={`${label}: ${formatted(cell, true)}`}
                      onClick={() => setFactorCode(code)}
                    >
                      <span>{label}</span>
                      <span className="roe-bar-track" aria-hidden="true">
                        <i
                          className="roe-zero"
                          style={{ left: `${(-lo / span) * 100}%` }}
                        />
                        <i
                          className={
                            value < 0
                              ? "roe-bar roe-negative"
                              : "roe-bar roe-positive"
                          }
                          style={{
                            left: `${((Math.min(0, value) - lo) / span) * 100}%`,
                            width: `${(Math.abs(value) / span) * 100}%`,
                          }}
                        />
                      </span>
                      <strong>
                        <Value cell={cell} signed />
                      </strong>
                    </button>
                  );
                })}
              </figure>
              <p className="support-text">
                Đóng góp được tính đối xứng qua {data.substitution_orders} thứ
                tự thay thế. Tổng đóng góp khớp chênh lệch trước khi làm tròn
                hiển thị; đây chưa phải kết luận doanh nghiệp tốt hơn hay nguyên
                nhân kinh tế.
              </p>
            </>
          )}
          {factor && (
            <div className="analysis-factor-detail">
              <h3>{factor.label}</h3>
              {involved.map((p) => (
                <div key={p.ticker}>
                  <p>
                    <strong>{p.ticker}</strong>:{" "}
                    <Value cell={p.factors[factor.code]} />
                    {p.run_id !== null && (
                      <>
                        {" "}
                        ·{" "}
                        <button
                          className="button"
                          onClick={() => onOpen(p.run_id!)}
                        >
                          Đối chiếu bản #{p.run_id}
                        </button>
                      </>
                    )}
                  </p>
                  <p className="support-text">
                    {(p.factors[factor.code].operands || []).map(
                      (code, index) => {
                        const input = p.inputs[code] || p.averages[code];
                        return input ? (
                          <span key={code}>
                            {index > 0 && " ÷ "}
                            {input.label}: <Value cell={input} />
                          </span>
                        ) : null;
                      },
                    )}
                    {factor.unit === "percent" && " × 100%"}
                  </p>
                </div>
              ))}
            </div>
          )}
        </>
      )}
      <details>
        <summary>Công thức và giới hạn sử dụng</summary>
        <p>
          Biên lợi nhuận = LNST / doanh thu thuần. Vòng quay tài sản = doanh thu
          thuần / tài sản bình quân. Hệ số vốn = tài sản bình quân / vốn chủ sở
          hữu bình quân.
        </p>
        {data.limitations.map((line) => (
          <p key={line}>{line}</p>
        ))}
      </details>
      <h3>Đối chiếu đầu vào</h3>
      {period.profiles.map((p) => (
        <StatementEvidence
          key={p.ticker}
          title={`${p.ticker} · Đầu vào, bình quân và nguồn`}
          inputs={p.inputs}
          calculated={p.averages}
          runId={p.run_id}
          sourceHash={p.source_sha256}
          onOpen={onOpen}
          openingReconciliation={p.opening_reconciliation}
          caption="Số đầu kỳ dùng để tính bình quân. Nếu RDP thiếu cột so sánh, có thể dùng BCTC năm trước đã duyệt trong lựa chọn."
        />
      ))}
    </section>
  );
}
