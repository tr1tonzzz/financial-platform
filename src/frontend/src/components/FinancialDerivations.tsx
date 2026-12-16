import { money, safeLink } from "../formatting";
import { dividendReasons, type FinancialInput } from "../dividends";
import { apiUrl } from "../api";

const display = (cell: FinancialInput) => {
  if (cell.value === null)
    return dividendReasons[cell.reason || ""] || "Chưa đủ dữ liệu hợp lệ";
  const amount = /^-?\d+$/.test(cell.value)
    ? money(cell.value)
    : Number(cell.value).toLocaleString("vi-VN", { maximumFractionDigits: 4 });
  return `${amount} ${cell.unit === "shares" ? "cổ phiếu" : cell.unit === "VND/share" ? "đồng/cổ phiếu" : "đồng"}`;
};

export function FinancialDerivations({
  inputs,
  codes,
}: {
  inputs: Record<string, FinancialInput>;
  codes: string[];
}) {
  const label = (code: string) => inputs[code]?.label || code;
  return (
    <div className="analysis-table-scroll">
      <table className="analysis-table">
        <thead>
          <tr>
            <th>Chỉ tiêu</th>
            <th>Số liệu</th>
            <th>Nguồn hoặc cách tính</th>
            <th>Đối chiếu</th>
          </tr>
        </thead>
        <tbody>
          {codes
            .filter((code) => inputs[code])
            .map((code) => {
              const cell = inputs[code];
              const calculation =
                cell.value_origin === "calculated" ? cell : cell.calculation;
              const formula = calculation?.formula?.replace(
                /[a-z][a-z_]+/g,
                (operand) => label(operand),
              );
              const source = cell.evidence;
              const pdf = cell.source_kind === "pdf_statement";
              const sourceLink =
                pdf && cell.run_id
                  ? `${apiUrl(`/reports/${cell.run_id}/source`)}${source?.pdf_page_index !== undefined ? `#page=${source.pdf_page_index + 1}` : ""}`
                  : safeLink(source?.source_url);
              const check = cell.reconciliation;
              return (
                <tr key={code}>
                  <th>{cell.label || label(code)}</th>
                  <td>
                    {display(cell)}
                    {cell.value !== null &&
                      cell.review_status !== "approved" && (
                        <small className="support-text"> · Chưa duyệt</small>
                      )}
                  </td>
                  <td>
                    {source?.statement_key && (
                      <p>
                        {sourceLink ? (
                          <a href={sourceLink} target="_blank" rel="noreferrer">
                            {pdf
                              ? `PDF · trang ${(source.pdf_page_index ?? 0) + 1}`
                              : `Bảng SSC ${source.statement_key}`}
                          </a>
                        ) : (
                          `Bảng SSC ${source.statement_key}`
                        )}
                        {source.row_code && ` · Dòng ${source.row_code}`}
                        {source.row_label && ` · ${source.row_label}`}
                      </p>
                    )}
                    {formula && <p>Tự tính: {formula}.</p>}
                    {calculation?.missing_inputs?.length ? (
                      <p>
                        Còn thiếu:{" "}
                        {calculation.missing_inputs.map(label).join("; ")}.
                      </p>
                    ) : null}
                    {calculation?.conflicting_inputs?.length ? (
                      <p>
                        Cần đối chiếu:{" "}
                        {calculation.conflicting_inputs.map(label).join("; ")}.
                      </p>
                    ) : null}
                  </td>
                  <td>
                    {check?.status === "matched"
                      ? "Khớp số công bố và số tự tính"
                      : check?.status === "within_source_precision"
                        ? "Chênh lệch trong độ chính xác của ô công bố"
                        : check?.status === "different"
                          ? `Chênh lệch cần đối chiếu. Số tự tính: ${calculation ? display(calculation) : "—"}`
                          : cell.value_origin === "calculated" &&
                              cell.value !== null
                            ? "Tự tính từ các đầu vào có nguồn"
                            : "Chưa đủ dữ liệu đối chiếu độc lập"}
                    {cell.comparative_check?.status === "different" && (
                      <p role="status" className="notice">
                        Khác cột so sánh của BCTC năm sau:{" "}
                        {display(cell.comparative_check.comparative)}. Giữ riêng
                        hai số, cần đối chiếu trước khi dùng Payout.
                      </p>
                    )}
                  </td>
                </tr>
              );
            })}
        </tbody>
      </table>
    </div>
  );
}
