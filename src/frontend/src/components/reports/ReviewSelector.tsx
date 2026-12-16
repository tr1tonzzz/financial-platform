import { date } from "../../display";
import { sourceName } from "../../formatting";
import type { DocumentRow } from "../../documentCatalog";

/** Chọn báo cáo (BCTC hoặc quyền, cổ tức) cần duyệt ở tab Duyệt dữ liệu. */
export function ReviewSelector({
  rows,
  selectedKey,
  loading,
  dividendError,
  onChoose,
}: {
  rows: DocumentRow[];
  selectedKey: string;
  loading: boolean;
  dividendError: string;
  onChoose: (row: DocumentRow) => void;
}) {
  return (
    <section
      className="panel analysis-section"
      aria-label="Chọn báo cáo để duyệt"
    >
      <label>
        Báo cáo cần duyệt
        <select
          aria-label="Báo cáo cần duyệt"
          value={selectedKey}
          onChange={(e) => {
            const row = rows.find((r) => r.key === e.target.value);
            if (row) onChoose(row);
          }}
        >
          {!rows.length && <option value="">Chưa có báo cáo</option>}
          {rows.map((row) => (
            <option key={row.key} value={row.key}>
              {row.ticker} ·{" "}
              {row.startYear === row.endYear
                ? row.endYear
                : `${row.startYear}–${row.endYear}`}{" "}
              ·{" "}
              {row.kind === "financial"
                ? `BCTC - ${sourceName(row.report!.pipeline)}`
                : "Quyền và cổ tức"}{" "}
              · {date(row.updatedAt)}
            </option>
          ))}
        </select>
      </label>
      {loading && <p role="status">Đang cập nhật danh sách cần duyệt…</p>}
      {dividendError && (
        <p role="alert">Chưa đọc được báo cáo cổ tức: {dividendError}</p>
      )}
      {!loading && !rows.length && (
        <p>Chưa có dữ liệu để duyệt. Thu thập tại Thu thập & chuẩn hóa.</p>
      )}
    </section>
  );
}
