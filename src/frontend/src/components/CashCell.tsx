import { money } from "../formatting";
import { analysisReasons } from "../analytics";
import { dividendReasons, type CashValue } from "../dividends";

export const cashReasons: Record<string, string> = {
  ...analysisReasons,
  ...dividendReasons,
  unsupported_statement_source:
    "Chưa có bảng nguồn tài chính đã xác minh cho bản này",
  unresolved_cash_flow_method: "Chưa xác minh phương pháp lưu chuyển tiền tệ",
  missing_or_ambiguous_statement: "Thiếu hoặc có nhiều bảng lưu chuyển phù hợp",
  unresolved_line_definition: "Tên/định nghĩa dòng chưa phù hợp quy tắc ánh xạ",
  unexpected_outflow_sign: "Dòng chi mang dấu dương, cần đối chiếu nguồn",
  zero_selected_outflows: "Tổng hai khoản chi bằng 0; tỷ số không áp dụng",
  zero_distribution: "Không phát sinh khoản chi cho chủ sở hữu",
};
/** Ô tiền/tỷ số của phân tích dòng tiền G02: số tỷ đồng hoặc lý do khi không tính được. */
export function CashCell({ value }: { value: CashValue }) {
  if (value.reason === "zero_distribution")
    return <span>Không phát sinh khoản chi</span>;
  return value.value === null ? (
    <span>
      <span aria-hidden="true">—</span>
      <small className="analysis-reason">
        <span className="sr-only">{value.label || "Chỉ tiêu"}: </span>
        {cashReasons[value.reason || ""] || "Chưa đủ dữ liệu hợp lệ"}
      </small>
    </span>
  ) : (
    <span
      title={[
        `${value.value} ${value.unit === "VND" ? "đồng" : "lần"}`,
        value.run_id
          ? `BCTC #${value.run_id}${value.source_column_role === "comparative" ? ` · cột so sánh trong BCTC ${value.source_fiscal_year}` : ""}`
          : "",
      ]
        .filter(Boolean)
        .join(" · ")}
    >
      {value.unit === "VND"
        ? money(value.value, "billion")
        : `${Number(value.value).toLocaleString("vi-VN", { maximumFractionDigits: 4 })} lần`}
      {value.value_origin === "calculated" && <small> · Tự tính</small>}
    </span>
  );
}
