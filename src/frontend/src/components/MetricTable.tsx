import { FileText } from "lucide-react";
import { Badge } from "./Badge";
import { money } from "../formatting";
import type { Metric, Report } from "../types";
export function MetricTable({
  report,
  unit,
  approvedOnly,
  onSelect,
}: {
  report: Report;
  unit: "VND" | "billion";
  approvedOnly: boolean;
  onSelect: (metric: Metric) => void;
}) {
  return (
    <div
      className="table-scroll data-table-scroll"
      role="region"
      tabIndex={0}
      aria-label="Bảng chỉ tiêu tài chính nền"
    >
      <table className="financial-table">
        <thead>
          <tr>
            <th>Chỉ tiêu</th>
            <th>Kỳ / ngày số dư</th>
            <th className="numeric">
              {unit === "VND" ? "Giá trị (VND)" : "Giá trị (tỷ đồng)"}
            </th>
            <th>Trạng thái</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {report.metrics.map((m) => (
            <tr key={m.metric_code}>
              <th scope="row">
                <strong>{m.label}</strong>
                <small>
                  {m.evidence.period_kind === "duration"
                    ? "Số phát sinh trong kỳ"
                    : m.evidence.period_kind === "instant"
                      ? "Số dư tại ngày báo cáo"
                      : "Chưa xác định loại kỳ"}
                </small>
              </th>
              <td>
                {m.evidence.as_of_date ||
                  (m.evidence.period_start
                    ? `${m.evidence.period_start} → ${m.evidence.period_end}`
                    : report.fiscal_year)}
              </td>
              <td className="numeric">
                <button
                  className="amount-button"
                  aria-label={`Xem nguồn ${m.label}`}
                  onClick={() => onSelect(m)}
                >
                  {money(approvedOnly ? m.approved_value : m.value, unit)}
                </button>
                {approvedOnly && m.approved_value === null && (
                  <small>Chưa có giá trị đã duyệt</small>
                )}
                {m.value_origin === "human_review_correction" && (
                  <small>Đã sửa thủ công</small>
                )}
              </td>
              <td>
                <Badge status={m.review_status} missing={m.value === null} />
              </td>
              <td>
                <button
                  className="source-button"
                  aria-label={`Xem nguồn ${m.label}`}
                  onClick={() => onSelect(m)}
                >
                  <FileText size={17} />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
