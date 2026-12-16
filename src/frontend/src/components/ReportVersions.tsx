import type { ReportSummary } from "../types";
import { reportPeriods, periodKey, selectedReport } from "../reportSelection";
import { sourceName } from "../formatting";
export function ReportVersions({
  reports,
  tickers,
  start,
  end,
  overrides,
  onChange,
  disabled = false,
}: {
  reports: ReportSummary[];
  tickers: string[];
  start: string;
  end: string;
  overrides: Record<string, number>;
  onChange: (value: Record<string, number>) => void;
  disabled?: boolean;
}) {
  const periods = reportPeriods(reports, tickers, start, end);
  return (
    <details className="report-version-options">
      <summary>Chọn bản dữ liệu theo giai đoạn (tùy chọn)</summary>
      <p className="support-text">
        Mặc định ưu tiên bộ bảng đã duyệt, rồi bản đã duyệt đủ chỉ tiêu nền, rồi
        bảng SSC trước bảng RDP, sau đó đến bản thu gần nhất; trang Cổ tức dùng
        cùng thứ tự. ROE, DuPont và cầu nối CFO cần duyệt bộ bảng. Bạn có thể
        chọn lại từng năm; đổi chế độ không tự đổi phiên bản.
      </p>
      <div className="analysis-version-grid">
        {periods.map((row) => {
          const explicit = overrides[periodKey(row)];
          const unavailable = Boolean(
            explicit && !row.options.some((r) => r.run_id === explicit),
          );
          return (
            <label key={periodKey(row)}>
              {row.ticker} · {row.year}
              <select
                aria-label={`Phiên bản ${row.ticker} ${row.year}`}
                disabled={disabled}
                value={unavailable ? explicit : selectedReport(row, overrides)}
                onChange={(e) =>
                  onChange({
                    ...overrides,
                    [periodKey(row)]: Number(e.target.value),
                  })
                }
              >
                <option value={0}>Không sử dụng năm này</option>
                {unavailable && (
                  <option value={explicit} disabled>
                    Bản #{explicit} không còn trong nguồn đang chọn · cần chọn
                    lại
                  </option>
                )}
                {row.options.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    {sourceName(r.pipeline)} · Bản #{r.run_id} ·{" "}
                    {r.dataset_approved
                      ? "Bộ bảng đã duyệt"
                      : `${r.counts.approved}/${r.counts.total} chỉ tiêu nền đã duyệt`}{" "}
                    · {r.created_at.slice(0, 10)}
                  </option>
                ))}
              </select>
            </label>
          );
        })}
      </div>
      {!periods.length && (
        <p className="support-text">
          Chọn doanh nghiệp và giai đoạn có dữ liệu trước.
        </p>
      )}
    </details>
  );
}
