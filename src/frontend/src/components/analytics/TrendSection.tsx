import { useState } from "react";
import { FinancialChart } from "../FinancialChart";
import { indexToBase, type AnalysisResult } from "../../analytics";
import { pointValue } from "./values";

/** Mã đặc biệt: vẽ LNST và dòng tiền kinh doanh trên cùng biểu đồ (chỉ khi phân tích một doanh nghiệp). */
export const PROFIT_CASHFLOW = "profit_cashflow";

/** Biểu đồ xu hướng theo năm của một chỉ tiêu; bấm vào điểm để mở bản dữ liệu nguồn. */
export function TrendSection({
  kind,
  result,
  labels,
  metric,
  unit,
  onMetricChange,
  onOpen,
}: {
  kind: "analysis" | "comparison";
  result: AnalysisResult;
  labels: Record<string, string>;
  metric: string;
  unit: string;
  onMetricChange: (metric: string) => void;
  onOpen: (run: number) => void;
}) {
  const [indexed, setIndexed] = useState(false);
  const raw =
    metric === PROFIT_CASHFLOW
      ? ["net_income_total", "cfo"].map((code) => ({
          name: labels[code],
          values: result.series[0].points.map((p) => p.metrics[code].value),
        }))
      : result.series.map((s) => ({
          name: s.ticker,
          values: s.points.map((p) => pointValue(p, metric).value),
        }));
  // Chỉ quy về gốc 100 với số tiền: tỷ số %/lần đã là số tương đối.
  const canIndex = unit === "VND" && result.years.length > 1;
  const useIndex = canIndex && indexed;
  const series = useIndex
    ? raw.map((s) => ({ ...s, values: indexToBase(s.values) }))
    : raw;
  const excluded = series.filter((s) => s.values === null).map((s) => s.name);
  return (
    <section className="panel analysis-section">
      <div className="analysis-actions">
        <h2>Xu hướng tài chính</h2>
        <label>
          Chỉ tiêu biểu đồ
          <select
            aria-label="Chỉ tiêu biểu đồ"
            value={metric}
            onChange={(e) => onMetricChange(e.target.value)}
          >
            {kind === "analysis" && (
              <option value={PROFIT_CASHFLOW}>
                LNST và dòng tiền kinh doanh
              </option>
            )}
            {Object.entries(labels).map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {canIndex && (
        <label>
          <input
            type="checkbox"
            checked={indexed}
            onChange={(e) => setIndexed(e.target.checked)}
          />{" "}
          Quy về năm {result.years[0]} = 100 để so tốc độ thay đổi
        </label>
      )}
      {useIndex && excluded.length > 0 && (
        <p className="support-text">
          Không quy đổi được {excluded.join(", ")}: thiếu số năm{" "}
          {result.years[0]} hoặc số đó không dương.
        </p>
      )}
      <FinancialChart
        metricLabel={metric === PROFIT_CASHFLOW ? undefined : labels[metric]}
        years={result.years}
        unit={useIndex ? "index" : unit}
        series={series.map((s) => ({
          ...s,
          values: s.values ?? result.years.map(() => null),
        }))}
        onPoint={(si, i) => {
          // Biểu đồ LNST/CFO có hai đường nhưng cùng một doanh nghiệp.
          const run =
            result.series[kind === "analysis" ? 0 : si].points[i].run_id;
          if (run) onOpen(run);
        }}
      />
    </section>
  );
}
