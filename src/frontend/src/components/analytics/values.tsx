import { money } from "../../formatting";
import { analysisReasons } from "../../analytics";
import type { AnalysisPoint, AnalysisValue } from "../../analytics";

/** Lý do một ô phân tích để trống, theo mã lý do backend trả về. */
export function reason(v: AnalysisValue) {
  return v.reason
    ? analysisReasons[v.reason] || "Chưa đủ dữ liệu hợp lệ để tính"
    : "";
}

/** Giá trị đã định dạng theo đơn vị: VND hiển thị theo tỷ đồng, tỷ lệ theo % hoặc lần. */
export function formatted(v: AnalysisValue, unit: string) {
  if (v.value === null) return "—";
  if (unit === "VND") {
    // Trung vị của hai số VND có thể có 0,5 đồng; làm tròn để hiển thị tỷ đồng bằng số nguyên chính xác.
    const negative = v.value.startsWith("-");
    const [whole, fraction = ""] = v.value.replace(/^-/, "").split(".");
    const denominator = 10n ** BigInt(fraction.length);
    const numerator = BigInt(whole + fraction);
    const millions =
      (numerator + 500000n * denominator) / (1000000n * denominator);
    return money(
      String((negative ? -millions : millions) * 1000000n),
      "billion",
    );
  }
  return `${Number(v.value).toLocaleString("vi-VN", { maximumFractionDigits: 4 })}${unit === "percent" ? " %" : " lần"}`;
}

/** Một giá trị phân tích; ô trống hiện kèm lý do thay vì số 0. */
export function Cell({ value, unit }: { value: AnalysisValue; unit: string }) {
  return (
    <span title={value.value ?? reason(value)}>
      {formatted(value, unit)}
      {value.value === null && (
        <small className="analysis-reason">{reason(value)}</small>
      )}
    </span>
  );
}

/** Chênh lệch (Δ) và tăng trưởng (%) so với mốc; không hiện khi chưa có chênh lệch. */
export function Movement({
  change,
  unit,
}: {
  change: { delta: AnalysisValue; growth: AnalysisValue };
  unit: string;
}) {
  if (change.delta.value === null) return null;
  return (
    <small className="analysis-reason">
      Δ{" "}
      {unit === "VND"
        ? money(change.delta.value, "billion") + " tỷ"
        : Number(change.delta.value).toLocaleString("vi-VN", {
            maximumFractionDigits: 4,
          }) + (unit === "percent" ? " điểm %" : " lần")}
      {" · "}
      {change.growth.value === null
        ? // Nền âm hoặc 0 (lỗ, nợ ròng âm) không có % tăng trưởng có nghĩa; nói rõ thay vì "mẫu số".
          change.growth.reason === "nonpositive_denominator"
          ? "nền ≤ 0, không tính %"
          : reason(change.growth)
        : Number(change.growth.value).toLocaleString("vi-VN", {
            maximumFractionDigits: 2,
          }) + " %"}
    </small>
  );
}

/** Chỉ tiêu nền và tỷ số nằm ở hai nhóm khác nhau trong kết quả; đọc chung theo mã. */
export const pointValue = (point: AnalysisPoint, code: string) =>
  point.metrics[code] || point.ratios[code];

/** Nhãn hiển thị cho mọi chỉ tiêu và tỷ số có trong kết quả. */
export function resultLabels(result: {
  metric_labels: Record<string, string>;
  series: { points: AnalysisPoint[] }[];
}): Record<string, string> {
  return {
    ...result.metric_labels,
    ...Object.fromEntries(
      Object.entries(result.series[0].points[0].ratios).map(([code, r]) => [
        code,
        r.label || code,
      ]),
    ),
  };
}
