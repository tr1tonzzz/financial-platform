import type { AnalysisValue } from "../analytics";
import { dividendReasons, dividendValue } from "../dividends";

/** Ô thiếu hiện dấu gạch kèm lý do ngắn ngay trong ô: người đọc không phải trỏ chuột mới biết vì sao trống. */
export function DividendMetric({
  cell,
  label,
  details,
}: {
  cell: AnalysisValue & { blockers?: string[] };
  label: string;
  details?: string;
}) {
  if (cell.value !== null) return <>{dividendValue(cell)}</>;
  const reasons =
    [...new Set([cell.reason, ...(cell.blockers || [])].filter(Boolean))]
      .map((reason) => dividendReasons[reason!] || reason)
      .join("; ") || "Chưa đủ dữ liệu";
  return (
    <span title={[reasons, details].filter(Boolean).join("; ")}>
      <span aria-hidden="true">—</span>
      <small className="analysis-reason">
        <span className="sr-only">{label}: </span>
        {reasons}
      </small>
    </span>
  );
}
