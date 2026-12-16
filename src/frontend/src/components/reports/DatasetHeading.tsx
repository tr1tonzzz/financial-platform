import { ArrowDownToLine } from "lucide-react";
import { apiUrl } from "../../api";
import { sourceName } from "../../formatting";
import { isSscReport, reportReviewLabel } from "../../reportSelection";
import { Badge } from "../Badge";
import type { Report, ReportSummary } from "../../types";

/** Tiêu đề bản dữ liệu đang xem cùng các thao tác xuất CSV, khai thác và phân tích. */
export function DatasetHeading({
  report,
  page,
  showStatus,
  approvedOnly,
  onOpenData,
  onAnalyze,
}: {
  report: Report;
  page: "manage" | "data";
  /** Hiện trạng thái duyệt và thao tác; tab duyệt/lỗi đã có biểu mẫu riêng. */
  showStatus: boolean;
  /** Khai thác ở chế độ chỉ số đã duyệt: CSV chỉ xuất số đã duyệt. */
  approvedOnly: boolean;
  onOpenData: (runId: number) => void;
  onAnalyze?: (report: ReportSummary) => void;
}) {
  return (
    <section className="panel dataset-heading">
      <div className="company-cell">
        <span className="ticker-mark large">{report.ticker}</span>
        <div>
          <h2>
            {report.company_name || report.ticker}{" "}
            <span className="light">/ {report.fiscal_year}</span>
          </h2>
          <p>
            {report.scope === "consolidated"
              ? "Báo cáo tài chính hợp nhất"
              : report.scope}{" "}
            · Bản dữ liệu #{report.run_id} · {sourceName(report.pipeline)}
          </p>
          {showStatus && (
            <Badge
              status={
                report.dataset_approved || report.review_status === "approved"
                  ? "approved"
                  : report.review_status
              }
            >
              {reportReviewLabel(report)}
            </Badge>
          )}
        </div>
      </div>
      {showStatus && (
        <div className="dataset-actions">
          {page === "data" && (
            <details className="export-scope">
              <summary>Phạm vi CSV</summary>
              <p>
                Chỉ tiêu nền của bản #{report.run_id} theo chế độ đang chọn, đơn
                vị VND. Không bao gồm bảng nguồn đang xem.
              </p>
            </details>
          )}
          <a
            className="button"
            href={apiUrl(
              `/reports/${report.run_id}/export.csv${approvedOnly ? "?approved_only=true" : ""}`,
            )}
          >
            <ArrowDownToLine size={16} />
            Xuất CSV · {approvedOnly ? "số đã duyệt" : "số đang dùng"}
          </a>
          {page === "manage" && (
            <button
              className="button primary"
              onClick={() => onOpenData(report.run_id)}
            >
              Khai thác bộ dữ liệu{" "}
            </button>
          )}
          {page === "data" && onAnalyze && (
            <button
              className="button"
              disabled={!isSscReport(report)}
              title={
                !isSscReport(report)
                  ? "Phân tích chính dùng bảng SSC đã xác minh; bản PDF dùng để đối chiếu."
                  : undefined
              }
              onClick={() => onAnalyze(report)}
            >
              Phân tích doanh nghiệp{" "}
            </button>
          )}
        </div>
      )}
    </section>
  );
}
