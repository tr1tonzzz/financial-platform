import type { AnalysisResult } from "../../analytics";

export type DetailView = "overview" | "cash_flow" | "roe";

/** Ngữ cảnh kết quả (chế độ, doanh nghiệp, giai đoạn) và các tab nội dung phân tích. */
export function ResultToolbar({
  kind,
  result,
  view,
  onViewChange,
}: {
  kind: "analysis" | "comparison";
  result: AnalysisResult;
  view: DetailView;
  onViewChange: (view: DetailView) => void;
}) {
  const preview = result.mode === "preview";
  const hasRoe =
    (kind === "analysis" && result.roe_analysis) ||
    (kind === "comparison" && result.roe_comparison);
  return (
    <div
      className="analysis-toolbar"
      id={`${kind}-results`}
      tabIndex={-1}
      role="region"
      aria-label={
        kind === "analysis"
          ? "Kết quả phân tích tài chính"
          : "Kết quả so sánh tài chính"
      }
    >
      <div className="analysis-context">
        <span
          className={
            preview ? "analysis-mode-preview" : "analysis-mode-approved"
          }
        >
          {preview ? "XEM THỬ" : "Chỉ số đã duyệt"}
        </span>
        <span>
          {preview
            ? "Có thể chứa số chưa duyệt"
            : "Ô chưa đủ điều kiện để trống kèm lý do"}
        </span>
        {/* Mã và giai đoạn đã nằm ở tiêu đề trang; ở đây chỉ giữ mốc so sánh. */}
        {result.baseline && <span>Mốc so sánh {result.baseline}</span>}
      </div>
      <div
        className="workspace-tabs"
        role="group"
        aria-label={
          kind === "comparison"
            ? "Nội dung so sánh tài chính"
            : "Nội dung phân tích tài chính"
        }
      >
        <button
          aria-pressed={view === "overview"}
          onClick={() => onViewChange("overview")}
        >
          {kind === "comparison" ? "So sánh chỉ tiêu" : "Xu hướng tài chính"}
        </button>
        {kind === "analysis" && result.cash_flow_analysis && (
          <button
            aria-pressed={view === "cash_flow"}
            onClick={() => onViewChange("cash_flow")}
          >
            Lợi nhuận → dòng tiền
          </button>
        )}
        {hasRoe && (
          <button
            aria-pressed={view === "roe"}
            onClick={() => onViewChange("roe")}
          >
            {kind === "analysis" ? "ROE & DuPont" : "Phân rã ROE"}
          </button>
        )}
      </div>
    </div>
  );
}
