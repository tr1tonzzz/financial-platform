import { useId } from "react";
import { money } from "../../formatting";
import { formulaName, originName, reviewName } from "../../analytics";
import type { AnalysisResult, AnalysisValue } from "../../analytics";
import { formatted, pointValue, reason } from "./values";

/** Ô tóm tắt chỉ cần hai chữ số thập phân cho tỷ lệ; bảng chi tiết vẫn giữ đủ bốn chữ số. */
function brief(v: AnalysisValue, unit: string) {
  if (v.value === null || unit === "VND") return formatted(v, unit);
  const n = Number(v.value).toLocaleString("vi-VN", {
    maximumFractionDigits: 2,
  });
  return unit === "percent" ? `${n} %` : `${n} lần`;
}

/**
 * Thay đổi ghi bằng dấu +/− như bảng giá, không dùng mũi tên hay màu tốt/xấu
 * (nợ tăng không cùng nghĩa với lợi nhuận tăng). Dùng dấu trừ chuẩn "−".
 */
function signed(value: string, suffix: string) {
  const n = Number(value);
  const text = Math.abs(n).toLocaleString("vi-VN", {
    maximumFractionDigits: suffix === " %" ? 1 : 2,
  });
  return `${n > 0 ? "+" : n < 0 ? "−" : ""}${text}${suffix}`;
}

/**
 * Các chỉ tiêu nhà đầu tư cần đọc đầu tiên: quy mô và biên, lợi nhuận, dòng tiền,
 * chất lượng lợi nhuận và đòn bẩy. Ô chưa có số vẫn hiện "—" kèm trạng thái thiếu.
 */
const KEY_CODES = [
  "net_revenue",
  "gross_margin",
  "net_income_total",
  "cfo",
  "cash_conversion",
  "liabilities_to_assets",
];

/** Bề rộng tối thiểu của ô soi nguồn, khớp `.key-figure-lens` (max(100%, 280px)). */
const LENS_WIDTH = 280;

/**
 * Ô soi nguồn mở về bên phải ô; nếu như thế sẽ vượt mép phải trang thì căn theo mép phải
 * của ô. Đo lúc mở vì lưới tự xuống dòng nên ô sát mép không cố định theo thứ tự.
 */
function alignLens(event: { currentTarget: HTMLElement }) {
  const tile = event.currentTarget;
  const { left, width } = tile.getBoundingClientRect();
  const overflow =
    left + Math.max(width, LENS_WIDTH) >
    document.documentElement.clientWidth - 8;
  tile.dataset.lensAlign = overflow ? "end" : "start";
}

/**
 * Dải số liệu chính của năm gần nhất kèm thay đổi so với năm trước.
 * Mỗi ô là một nút: trỏ hoặc focus để soi nguồn (trạng thái duyệt, nguồn số liệu, bản dữ liệu),
 * bấm để mở bản dữ liệu.
 */
export function KeyFigures({
  result,
  labels,
  onOpen,
}: {
  result: AnalysisResult;
  labels: Record<string, string>;
  onOpen: (run: number) => void;
}) {
  const point = result.series[0].points.at(-1);
  const lensPrefix = useId();
  if (!point) return null;
  const codes = KEY_CODES.filter((code) => pointValue(point, code));
  if (!codes.length) return null;
  const previous = point.year - 1;
  return (
    <section
      className="key-figures"
      aria-label={`Số liệu chính năm ${point.year}`}
    >
      {codes.map((code) => {
        const value = pointValue(point, code);
        const ratio = point.ratios[code];
        const unit = ratio?.unit || "VND";
        const growth = point.changes[code]?.growth;
        const delta = point.changes[code]?.delta;
        const status =
          value.value === null
            ? "missing"
            : value.review_status === "approved" ||
                (ratio && result.mode === "approved")
              ? "approved"
              : "pending";
        const lensId = `${lensPrefix}-${code}`;
        return (
          <button
            type="button"
            className="key-figure"
            key={code}
            aria-describedby={lensId}
            disabled={!point.run_id}
            onClick={() => point.run_id && onOpen(point.run_id)}
            onPointerEnter={alignLens}
            onFocus={alignLens}
          >
            <span className="key-figure-label">
              {labels[code] || code}
              {/* Chỉ báo ngoại lệ: ô đã duyệt không cần nhãn (dải trên trang đã ghi chế độ). */}
              {status === "pending" && (
                <span className="key-figure-status">Chưa duyệt</span>
              )}
            </span>
            <strong>
              {brief(value, unit)}
              {value.value !== null && unit === "VND" && (
                <small> tỷ đồng</small>
              )}
            </strong>
            <span className="key-figure-change">
              {delta?.value == null
                ? value.value === null
                  ? reason(value)
                  : `Năm ${point.year}`
                : unit === "VND"
                  ? growth?.value == null
                    ? `So với ${previous}`
                    : `${signed(growth.value, " %")} so với ${previous}`
                  : `${signed(delta.value, unit === "percent" ? " điểm %" : " lần")} so với ${previous}`}
            </span>
            <span className="key-figure-lens source-lens" id={lensId}>
              <span className="lens-title">
                Soi nguồn · {result.series[0].ticker} · {point.year}
              </span>
              {value.value !== null && unit === "VND" && (
                <span className="lens-exact">{money(value.value)} đồng</span>
              )}
              {/* Doanh thu, LN gộp… đọc thẳng từ báo cáo (không có toán hạng): hiện trạng thái như chỉ tiêu nền. */}
              {ratio?.operands?.length ? (
                <span>
                  Công thức: {formulaName(ratio, result.metric_labels)}
                </span>
              ) : (
                <>
                  <span>Trạng thái: {reviewName(value.review_status)}</span>
                  <span>Nguồn số liệu: {originName(value.value_origin)}</span>
                </>
              )}
              <span>
                {point.run_id
                  ? `Bản dữ liệu #${point.run_id} · bấm để mở`
                  : "Chưa có báo cáo cho năm này"}
              </span>
            </span>
          </button>
        );
      })}
    </section>
  );
}
