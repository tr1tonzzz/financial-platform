import { ExternalLink } from "lucide-react";
import { apiUrl } from "../../api";
import { money } from "../../formatting";
import { formulaName, originName, reviewName } from "../../analytics";
import type { AnalysisResult } from "../../analytics";
import { reason } from "./values";

/** Công thức tỷ số và số đầu vào của từng doanh nghiệp/năm, kèm liên kết tới chứng từ nguồn. */
export function FormulaTrace({
  kind,
  result,
  labels,
  onOpen,
}: {
  kind: "analysis" | "comparison";
  result: AnalysisResult;
  labels: Record<string, string>;
  onOpen: (run: number) => void;
}) {
  return (
    <details className="panel analysis-section analysis-formulas">
      <summary>Công thức và truy vết số đầu vào</summary>
      <p className="support-text">
        Các tỷ số được tính từ số liệu cùng kỳ, cùng phạm vi báo cáo. Tỷ số
        không là kết luận về chất lượng doanh nghiệp hoặc khuyến nghị đầu tư.
      </p>
      <ul>
        {/* Doanh thu, lợi nhuận gộp là số đọc thẳng từ báo cáo, không có công thức để liệt kê. */}
        {Object.values(result.series[0].points[0].ratios)
          .filter((r) => r.operands)
          .map((r) => (
            <li key={r.label}>
              {r.label} = {formulaName(r, result.metric_labels)}.
              {/* Phép trừ (vd. CFO − CAPEX) không có mẫu số; ô thiếu vẫn để trống kèm lý do. */}
              {(!r.formula || r.formula.includes("/")) &&
                " Chỉ tính khi mẫu số lớn hơn 0."}
            </li>
          ))}
      </ul>
      {result.series.flatMap((s) =>
        s.points.map((p) => (
          <details key={`${s.ticker}:${p.year}`}>
            <summary>
              {s.ticker} · {p.year} ·{" "}
              {p.run_id ? `Bản #${p.run_id}` : "Thiếu báo cáo"}
            </summary>
            {p.run_id && (
              <>
                <p>
                  SHA-256: <code>{p.source_sha256}</code>
                </p>
                <button className="button" onClick={() => onOpen(p.run_id!)}>
                  <ExternalLink size={14} />
                  Xem bản dữ liệu và chứng từ
                </button>
                <a
                  className="button"
                  href={apiUrl(`/reports/${p.run_id}/source`)}
                  target="_blank"
                  rel="noreferrer"
                >
                  Chứng từ nguồn
                </a>
              </>
            )}
            <div
              className="analysis-table-scroll"
              tabIndex={0}
              role="region"
              aria-label={
                kind === "analysis"
                  ? "Bảng chỉ tiêu theo năm"
                  : "Bảng so sánh doanh nghiệp"
              }
            >
              <table className="analysis-table">
                <thead>
                  <tr>
                    <th>Đầu vào</th>
                    <th>Giá trị (đồng)</th>
                    <th>Trạng thái</th>
                    <th>Nguồn số liệu</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(p.metrics).map(([code, v]) => (
                    <tr key={code}>
                      <th>{labels[code]}</th>
                      <td>{v.value === null ? reason(v) : money(v.value)}</td>
                      <td>{reviewName(v.review_status)}</td>
                      <td>{originName(v.value_origin)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        )),
      )}
    </details>
  );
}
