import { useState } from "react";
import {
  analysisReasons,
  formulaName,
  type RoeAnalysisResult,
  type RoeProfile,
} from "../analytics";
import { FinancialChart } from "./FinancialChart";
import {
  AnalysisValueView as Value,
  StatementEvidence,
} from "./AnalysisEvidence";

const valueAt = (profile: RoeProfile, code: string) =>
  code === "roe" ? profile.roe : profile.factors[code];

export function RoeAnalysis({
  data,
  year,
  onYearChange,
  onOpen,
}: {
  data: RoeAnalysisResult;
  year: number;
  onYearChange: (year: string) => void;
  onOpen: (run: number) => void;
}) {
  const [metric, setMetric] = useState("roe");
  const profile =
    data.profiles.find((p) => p.year === year) || data.profiles.at(-1);
  if (!profile) return null;
  const rows = [
    {
      code: "roe",
      label: profile.roe.label || "ROE hợp nhất",
      unit: profile.roe.unit || "percent",
    },
    ...data.factors,
  ];
  const selected = rows.find((row) => row.code === metric) || rows[0];
  return (
    <section
      className="panel analysis-section"
      aria-label="Phân tích ROE và DuPont"
    >
      <div className="analysis-actions">
        <div>
          <h2>{data.ticker} · ROE & DuPont</h2>
          <p>
            ROE = biên lợi nhuận ròng × vòng quay tài sản × hệ số tài sản/vốn
            chủ sở hữu.
          </p>
        </div>
        <label>
          Năm xem đầu vào
          <select
            aria-label="Năm phân tích ROE"
            value={profile.year}
            onChange={(e) => onYearChange(e.target.value)}
          >
            {data.profiles.map((p) => (
              <option key={p.year}>{p.year}</option>
            ))}
          </select>
        </label>
      </div>
      <p className="support-text">
        ROE hợp nhất dùng LNST toàn bộ doanh nghiệp và vốn chủ sở hữu bình quân
        đầu–cuối năm, bao gồm lợi ích không kiểm soát.
      </p>
      <div
        className="analysis-table-scroll"
        tabIndex={0}
        role="region"
        aria-label="Bảng ROE và thành phần DuPont theo năm"
      >
        <table className="analysis-table roe-summary-table">
          <thead>
            <tr>
              <th>Chỉ tiêu</th>
              {data.profiles.map((p) => (
                <th key={p.year}>{p.year}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.code}>
                <th>{row.label}</th>
                {data.profiles.map((p) => (
                  <td key={p.year}>
                    <Value cell={valueAt(p, row.code)} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <label>
        Chỉ tiêu biểu đồ sinh lời
        <select
          aria-label="Chỉ tiêu biểu đồ ROE"
          value={selected.code}
          onChange={(e) => setMetric(e.target.value)}
        >
          {rows.map((row) => (
            <option key={row.code} value={row.code}>
              {row.label}
            </option>
          ))}
        </select>
      </label>
      <FinancialChart
        years={data.profiles.map((p) => p.year)}
        metricLabel={selected.label}
        unit={selected.unit}
        series={[
          {
            name: data.ticker,
            values: data.profiles.map((p) => valueAt(p, selected.code).value),
          },
        ]}
        onPoint={(_, index) => {
          const run = data.profiles[index].run_id;
          if (run !== null) onOpen(run);
        }}
      />
      <div className="analysis-factor-detail">
        <h3>Công thức và kết quả năm {profile.year}</h3>
        {rows.map((row) => (
          <p key={row.code}>
            <strong>{row.label}</strong>:{" "}
            {formulaName(valueAt(profile, row.code), {})} ={" "}
            <Value cell={valueAt(profile, row.code)} />
          </p>
        ))}
        <p className="support-text">
          Mỗi chỉ tiêu có điều kiện đầu vào riêng. ROE vẫn có thể tính được khi
          thiếu doanh thu, nhưng các thành phần DuPont phụ thuộc doanh thu sẽ để
          trống.
        </p>
      </div>
      {!!profile.blockers.length && (
        <details open>
          <summary>Đầu vào hoặc thành phần chưa đủ điều kiện</summary>
          <ul>
            {profile.blockers
              .filter(
                (b) =>
                  b.input in profile.inputs ||
                  !profile.blockers.some(
                    (item) => item.input in profile.inputs,
                  ),
              )
              .map((b) => (
                <li key={b.input}>
                  {b.label}:{" "}
                  {analysisReasons[b.reason] || "Chưa đủ dữ liệu hợp lệ"}
                </li>
              ))}
          </ul>
        </details>
      )}
      <StatementEvidence
        key={`${data.ticker}:${profile.year}`}
        title={`${data.ticker} · ${profile.year} · Đầu vào, bình quân và nguồn`}
        inputs={profile.inputs}
        calculated={profile.averages}
        runId={profile.run_id}
        sourceHash={profile.source_sha256}
        onOpen={onOpen}
        openingReconciliation={profile.opening_reconciliation}
        caption="Số đầu kỳ dùng để tính bình quân. Nếu RDP thiếu cột so sánh, có thể dùng BCTC năm trước đã duyệt trong lựa chọn."
      />
      <details>
        <summary>Giới hạn sử dụng ROE & DuPont</summary>
        {data.limitations.map((line) => (
          <p key={line}>{line}</p>
        ))}
      </details>
    </section>
  );
}
