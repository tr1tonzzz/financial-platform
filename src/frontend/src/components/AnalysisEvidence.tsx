import { apiUrl } from "../api";
import {
  analysisReasons,
  reviewName,
  type AnalysisValue,
  type StatementInput,
} from "../analytics";
import { money } from "../formatting";

const reason = (cell: AnalysisValue) =>
  analysisReasons[cell.reason || ""] || "Chưa đủ dữ liệu hợp lệ";
export function formatAnalysisValue(cell: AnalysisValue, signed = false) {
  if (cell.value === null) return "—";
  if (cell.unit === "VND") {
    const [whole, fraction] = cell.value.split(".");
    const positive = !cell.value.startsWith("-") && /[1-9]/.test(cell.value);
    return `${signed && positive ? "+" : ""}${money(whole)}${fraction ? `,${fraction}` : ""} đồng`;
  }
  const value = Number(cell.value);
  const suffix =
    cell.unit === "percent"
      ? "%"
      : cell.unit === "percentage_points"
        ? "điểm %"
        : "lần";
  return `${signed && value > 0 ? "+" : ""}${value.toLocaleString("vi-VN", { maximumFractionDigits: 4 })} ${suffix}`;
}

export function AnalysisValueView({
  cell,
  signed = false,
}: {
  cell: AnalysisValue;
  signed?: boolean;
}) {
  return cell.value === null ? (
    <span>
      <span aria-hidden="true">—</span>
      <small className="analysis-reason">{reason(cell)}</small>
    </span>
  ) : (
    <span title={`${cell.value} · ${cell.formula || cell.unit || ""}`}>
      {formatAnalysisValue(cell, signed)}
    </span>
  );
}

export function StatementEvidence({
  title,
  inputs,
  calculated = {},
  runId,
  sourceHash,
  caption,
  openingReconciliation,
  onOpen,
}: {
  title: string;
  inputs: Record<string, StatementInput>;
  calculated?: Record<string, AnalysisValue>;
  runId: number | null;
  sourceHash: string | null;
  caption?: string;
  openingReconciliation?: import("../analytics").RoeProfile["opening_reconciliation"];
  onOpen: (run: number) => void;
}) {
  const entries = Object.entries(inputs);
  // JavaScript đưa khóa "10" lên trước "01"; sắp lại mã dòng số để đọc đúng thứ tự báo cáo.
  if (entries.every(([code]) => /^\d+$/.test(code))) {
    entries.sort(([a], [b]) => Number(a) - Number(b));
  }
  return (
    <details className="analysis-source">
      <summary>{title}</summary>
      {runId !== null && (
        <p className="analysis-actions">
          <button className="button" onClick={() => onOpen(runId!)}>
            Xem bản #{runId}
          </button>
          <a
            className="button"
            href={apiUrl(`/reports/${runId}/source`)}
            target="_blank"
            rel="noreferrer"
          >
            Bảng nguồn SSC
          </a>
        </p>
      )}
      <div
        className="analysis-table-scroll"
        tabIndex={0}
        role="region"
        aria-label={`Bảng đầu vào · ${title}`}
      >
        <table className="analysis-table">
          <thead>
            <tr>
              <th>Đầu vào</th>
              <th>Giá trị</th>
              <th>Trạng thái</th>
              <th>Vị trí nguồn</th>
            </tr>
          </thead>
          <tbody>
            {entries.map(([code, cell]) => (
              <tr key={code}>
                <th>{cell.label}</th>
                <td>
                  <AnalysisValueView cell={cell} />
                  {cell.value === null && (
                    <small className="analysis-reason">{reason(cell)}</small>
                  )}
                </td>
                <td>{reviewName(cell.review_status)}</td>
                <td>
                  {cell.run_id != null && cell.run_id !== runId && (
                    <p>
                      <button
                        className="button"
                        onClick={() => onOpen(cell.run_id!)}
                      >
                        Xem bản #{cell.run_id} · {cell.source_fiscal_year}
                      </button>
                      {cell.opening_basis && (
                        <small> Số cuối năm trước đã duyệt</small>
                      )}
                      {cell.evidence?.source_sha256 && (
                        <small> SHA-256 {cell.evidence.source_sha256}</small>
                      )}
                    </p>
                  )}
                  {cell.evidence?.row_code && (
                    <p>
                      Dòng {cell.evidence.row_code} · {cell.evidence.row_label}
                    </p>
                  )}
                  {cell.evidence?.columns?.map((column, i) => (
                    <p key={i}>
                      {column.label}: nguồn {column.raw_value || "trống"}; dùng{" "}
                      {column.used_value || "trống"}
                    </p>
                  ))}
                </td>
              </tr>
            ))}
            {Object.entries(calculated).map(([code, cell]) => (
              <tr key={code}>
                <th>{cell.label}</th>
                <td>
                  <AnalysisValueView cell={cell} />
                </td>
                <td colSpan={2}>(Số đầu năm + số cuối năm) / 2</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {sourceHash && (
        <p className="support-text">
          SHA-256: <code>{sourceHash}</code>
        </p>
      )}
      {caption && <p className="support-text">{caption}</p>}
      {Object.entries(openingReconciliation || {}).map(([key, check]) => (
        <p key={key}>
          {check.label} chênh{" "}
          <AnalysisValueView cell={check.difference} signed /> giữa cột so sánh
          đang dùng và{" "}
          {check.previous.run_id != null && (
            <button
              className="button"
              onClick={() => onOpen(check.previous.run_id!)}
            >
              BCTC năm trước #{check.previous.run_id}
            </button>
          )}
          . Số cuối năm trên BCTC năm trước là{" "}
          <AnalysisValueView cell={check.previous} />.
        </p>
      ))}
    </details>
  );
}
