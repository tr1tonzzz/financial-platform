import { money } from "../../formatting";
import { reportReviewLabel } from "../../reportSelection";
import type { Report } from "../../types";

type BalanceCheck = {
  check: string;
  column: number;
  status: string;
  difference_raw: string | null;
};

type PeriodCheck = {
  status: string;
  fiscal_year: number;
  column_role: string;
  difference_vnd: string;
  income: { used_value: string };
  cash_flow: { columns: { used_value: string }[] };
};

/**
 * Trạng thái duyệt và các chênh lệch tìm thấy trong bảng nguồn (phép cộng bảng, kỳ KQKD/LCTT).
 * Trang cha đặt key theo run_id để trạng thái mở/đóng được đặt lại khi đổi bản.
 */
export function DatasetChecks({
  report,
  open,
  showReviewSummary,
}: {
  report: Report;
  open: boolean;
  showReviewSummary: boolean;
}) {
  const balanceChecks = report.processing.balance_checks as
    BalanceCheck[] | null;
  const discrepancies = balanceChecks?.filter((c) => c.status === "fail") || [];
  const periodIssues = (
    (report.processing.period_checks || []) as PeriodCheck[]
  ).filter((check) => check.status === "different");
  const issueCount = discrepancies.length + periodIssues.length;
  return (
    <details className="dataset-checks" open={open ? true : undefined}>
      <summary>
        <span>Trạng thái và đối chiếu</span>
        <small>
          {reportReviewLabel(report)}
          {issueCount > 0
            ? ` · ${issueCount} chênh lệch trong bảng nguồn — xem chi tiết`
            : " · Xem chi tiết kiểm tra"}
        </small>
      </summary>
      {showReviewSummary && (
        <div className="notice">
          <span>
            <strong>
              {report.dataset_approved
                ? "Bộ dữ liệu đã được người vận hành duyệt."
                : `${report.counts.approved}/${report.counts.total} chỉ tiêu đã được người vận hành duyệt.`}
            </strong>{" "}
            {report.dataset_approved
              ? "Quyết định gắn với bản dữ liệu đang chọn; truy xuất nguồn để xem số gốc."
              : "Các bảng nguồn và số chưa duyệt vẫn dùng để kiểm tra, đối chiếu; không tự trở thành số chính thức."}
          </span>
        </div>
      )}
      {periodIssues.length > 0 && (
        <div role="status" className="notice discrepancy">
          <div>
            <strong>KQKD và LCTT đang chứa số liệu không khớp cùng kỳ.</strong>
            {periodIssues.map((check, index) => (
              <p key={index}>
                Năm {check.fiscal_year}: lợi nhuận trước thuế KQKD{" "}
                {money(check.income.used_value.replaceAll(",", ""))} so với LCTT
                gián tiếp{" "}
                {money(
                  check.cash_flow.columns[0].used_value.replaceAll(",", ""),
                )}
                .
              </p>
            ))}
            <p>
              Các cột mâu thuẫn được giữ nguyên để đối chiếu, không dùng làm số
              năm trong phân tích. Duyệt dữ liệu không tự sửa được kỳ. Cần kiểm
              tra các cột lũy kế hoặc cột so sánh năm sau có nguồn phù hợp.
            </p>
          </div>
        </div>
      )}
      {discrepancies.length > 0 && (
        <div className="notice discrepancy">
          <div>
            <strong>
              {report.dataset_approved
                ? "Bảng nguồn gốc có chênh lệch; số sửa đã được lưu trong quyết định duyệt."
                : "Phép cộng trong bảng nguồn có chênh lệch cần đối chiếu."}
            </strong>
            {discrepancies.map((c, index) => (
              <p key={index}>
                {c.check === "equity_subtotal"
                  ? "Vốn chủ sở hữu (400) − (410 + 430)"
                  : "Tổng tài sản (270) − (300 + 400)"}{" "}
                ·{" "}
                {report.statements.find((s) => s.key === "BCDKT")?.columns[
                  c.column
                ]?.label || `Cột ${c.column + 1}`}
                : {c.difference_raw} đơn vị nguồn.
              </p>
            ))}
            <p>
              Giữ nguyên số nguồn; đối chiếu chứng từ báo cáo trước khi quyết
              định duyệt.
            </p>
          </div>
        </div>
      )}
    </details>
  );
}
