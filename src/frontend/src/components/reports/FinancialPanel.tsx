import { tableName } from "../../display";
import { CoreMetricsReview } from "../CoreMetricsReview";
import { MetricTable } from "../MetricTable";
import { StatementTable } from "../StatementTable";
import type { EvidenceSelection, Report, Statement } from "../../types";

export type DisplayUnit = "VND" | "billion";

/** Bảng chỉ tiêu nền hoặc bảng BCTC nguồn đang chọn; ở tab duyệt có thêm thao tác duyệt sáu chỉ tiêu. */
export function FinancialPanel({
  report,
  tab,
  table,
  unit,
  onUnitChange,
  reviewing,
  metricsApprovedOnly,
  tableApprovedOnly,
  onSelect,
  onSaved,
}: {
  report: Report;
  tab: string;
  /** Bảng nguồn ứng với tab; không dùng khi tab là chỉ tiêu nền. */
  table?: Statement;
  unit: DisplayUnit;
  onUnitChange: (unit: DisplayUnit) => void;
  reviewing: boolean;
  metricsApprovedOnly: boolean;
  tableApprovedOnly: boolean;
  onSelect: (proof: EvidenceSelection) => void;
  onSaved: () => void;
}) {
  const core = tab === "core";
  return (
    <section className="panel financial-panel">
      <div className="panel-heading">
        <div>
          <h2>
            {core
              ? reviewing
                ? "Kiểm tra và duyệt chỉ tiêu"
                : "Chỉ tiêu tài chính"
              : tableName(tab)}
          </h2>
          <p>
            {core
              ? reviewing
                ? "Chọn chỉ tiêu, đối chiếu số gốc với nguồn và ghi quyết định duyệt."
                : "Chọn chỉ tiêu để xem định nghĩa, số gốc và vị trí nguồn."
              : "Các cột giữ nguyên nhãn trong báo cáo nguồn. Chọn một ô để xem ngữ cảnh."}
          </p>
        </div>
        {core && (
          <div className="financial-panel-actions">
            <label className="unit-label">
              Hiển thị
              <select
                value={unit}
                onChange={(e) => onUnitChange(e.target.value as DisplayUnit)}
              >
                <option value="VND">Đồng (VND)</option>
                <option value="billion">Tỷ đồng</option>
              </select>
            </label>
            {reviewing && (
              <CoreMetricsReview
                key={report.run_id}
                report={report}
                onSaved={onSaved}
              />
            )}
          </div>
        )}
      </div>
      {core ? (
        <MetricTable
          report={report}
          unit={unit}
          approvedOnly={metricsApprovedOnly}
          onSelect={(metric) => onSelect({ metric })}
        />
      ) : table ? (
        <StatementTable
          key={`${report.run_id}:${table.key}`}
          statement={table}
          approvedOnly={tableApprovedOnly}
          onSelect={(line, statement, columnIndex) =>
            onSelect({ line, statement, columnIndex })
          }
        />
      ) : null}
      <div className="table-footer">
        <span>
          {core
            ? `${report.counts.total} chỉ tiêu · số thiếu khác số 0`
            : `${table?.lines.length || 0} dòng · ${table?.review_status === "approved" ? "bộ dữ liệu đã duyệt" : "bảng nguồn chưa duyệt"}`}
        </span>
        <span>
          Bản dữ liệu #{report.run_id}
          {core && unit === "billion" ? " · làm tròn đến 0,001 tỷ đồng" : ""}
        </span>
      </div>
    </section>
  );
}
