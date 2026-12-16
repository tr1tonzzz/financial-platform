import { Maximize2, Minimize2 } from "lucide-react";
import { tableName } from "../../display";
import { sourceName } from "../../formatting";
import type { Report } from "../../types";

export type ValueMode = "extracted" | "approved";

/** Ngữ cảnh bản đang đọc, chế độ dữ liệu và các tab bảng ở trang khai thác. */
export function DataToolbar({
  report,
  readingMode,
  onReadingModeChange,
  valueMode,
  onValueModeChange,
  tab,
  onTabChange,
}: {
  report: Report;
  readingMode: boolean;
  onReadingModeChange: (value: boolean) => void;
  valueMode: ValueMode;
  onValueModeChange: (mode: ValueMode) => void;
  tab: string;
  onTabChange: (tab: string) => void;
}) {
  return (
    <section
      className="data-toolbar"
      id="data-results"
      aria-label="Ngữ cảnh và bảng dữ liệu"
    >
      <div className="data-context">
        {/* Ngoài chế độ tập trung, khối tiêu đề bản dữ liệu ngay phía trên đã ghi mã, năm và nguồn;
            chỉ nhắc lại khi khối đó bị ẩn để thanh này đứng một mình ở đầu màn hình. */}
        {readingMode && (
          <div className="data-context-identity">
            <strong>{report.ticker}</strong>
            <span>{report.fiscal_year}</span>
            <span>Bản #{report.run_id}</span>
            <span>{sourceName(report.pipeline)}</span>
          </div>
        )}
        <button
          className="text-button reading-toggle"
          aria-pressed={readingMode}
          onClick={(event) => {
            // Bật: giữ thanh này ở đầu màn hình. Tắt: quay về bộ chọn và đặt focus vào ô chọn đầu tiên.
            const target = readingMode
              ? document.getElementById("data-selection")
              : event.currentTarget.closest("section");
            onReadingModeChange(!readingMode);
            requestAnimationFrame(() => {
              target?.scrollIntoView({ block: "start" });
              if (readingMode)
                target?.querySelector("select")?.focus({ preventScroll: true });
            });
          }}
        >
          {readingMode ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
          {readingMode ? "Hiện bộ chọn báo cáo" : "Tập trung đọc"}
        </button>
      </div>
      <div className="value-mode" role="group" aria-label="Chế độ khai thác">
        <span>Chế độ dữ liệu</span>
        <button
          className={valueMode === "extracted" ? "chosen" : ""}
          aria-pressed={valueMode === "extracted"}
          onClick={() => onValueModeChange("extracted")}
        >
          Số đang dùng · kiểm tra
        </button>
        <button
          className={valueMode === "approved" ? "chosen" : ""}
          aria-pressed={valueMode === "approved"}
          onClick={() => onValueModeChange("approved")}
        >
          Chỉ số liệu đã duyệt
        </button>
      </div>
      <div
        className="function-tabs data-table-tabs"
        role="tablist"
        aria-label="Chức năng khai thác dữ liệu"
      >
        <button
          role="tab"
          aria-label="Chỉ tiêu tài chính"
          aria-selected={tab === "core"}
          onClick={() => onTabChange("core")}
        >
          <span>Chỉ tiêu tài chính</span>
          <small>{report.counts.total} chỉ tiêu nền</small>
        </button>
        {/* Bảng nguồn chưa duyệt không hiện ở chế độ chỉ số đã duyệt. */}
        {(valueMode === "extracted" || report.dataset_approved) &&
          report.statements.map((statement) => {
            const [label, ...details] = tableName(statement.key).split(" · ");
            const notApplicable = statement.metadata.applicable === false;
            const subtitle = [
              details.join(" · "),
              notApplicable ? "Không áp dụng" : "",
            ]
              .filter(Boolean)
              .join(" · ");
            return (
              <button
                key={statement.key}
                role="tab"
                aria-label={`${tableName(statement.key)}${notApplicable ? " (không áp dụng)" : ""}`}
                aria-selected={tab === statement.key}
                onClick={() => onTabChange(statement.key)}
              >
                <span>{label}</span>
                {subtitle && <small>{subtitle}</small>}
              </button>
            );
          })}
      </div>
    </section>
  );
}
