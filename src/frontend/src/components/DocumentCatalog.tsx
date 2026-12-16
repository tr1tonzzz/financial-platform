import { Trash2 } from "lucide-react";
import { date } from "../display";
import { sourceName } from "../formatting";
import type { DocumentRow } from "../documentCatalog";
import type { ReportSummary } from "../types";
import { Badge } from "./Badge";

export function DocumentCatalog({
  rows,
  selectedKey,
  loading,
  onSelect,
  onReview,
  onDelete,
}: {
  rows: DocumentRow[];
  selectedKey: string;
  loading: boolean;
  onSelect: (row: DocumentRow) => void;
  onReview: (row: DocumentRow) => void;
  onDelete: (report: ReportSummary) => void;
}) {
  return (
    <section className="panel report-panel">
      <div className="panel-heading">
        <div>
          <h2>Báo cáo trong kho</h2>
          <p>Chọn báo cáo để xem số liệu, chứng từ hoặc duyệt.</p>
        </div>
        <span className="count">{rows.length} báo cáo</span>
      </div>
      {loading && <p role="status">Đang cập nhật danh sách báo cáo…</p>}
      <div
        className="table-scroll"
        role="region"
        aria-label="Danh mục báo cáo, cuộn để xem các hàng và cột"
        tabIndex={0}
      >
        <table className="report-table">
          <thead>
            <tr>
              <th>Doanh nghiệp / kỳ</th>
              <th>Loại báo cáo</th>
              <th>Nguồn / cập nhật</th>
              <th>Nội dung</th>
              <th>Trạng thái</th>
              <th>Thao tác</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr
                key={row.key}
                className={row.key === selectedKey ? "selected" : ""}
                aria-selected={row.key === selectedKey}
                tabIndex={0}
                aria-label={`Chọn báo cáo ${row.ticker} ${row.startYear === row.endYear ? row.endYear : `${row.startYear}–${row.endYear}`}, ${row.kind === "financial" ? "BCTC" : "cổ tức"}`}
                onClick={() => onSelect(row)}
                onKeyDown={(e) => {
                  if (
                    e.target === e.currentTarget &&
                    (e.key === "Enter" || e.key === " ")
                  ) {
                    e.preventDefault();
                    onSelect(row);
                  }
                }}
              >
                <td>
                  <div className="company-cell">
                    <span className="ticker-mark">{row.ticker}</span>
                    <div>
                      <strong>{row.company}</strong>
                      <small>
                        {row.startYear === row.endYear
                          ? row.endYear
                          : `${row.startYear}–${row.endYear}`}
                      </small>
                    </div>
                  </div>
                </td>
                <td>
                  {row.kind === "financial"
                    ? "Báo cáo tài chính"
                    : "Quyền và cổ tức"}
                </td>
                <td>
                  {row.report
                    ? sourceName(row.report.pipeline)
                    : "Thông báo VSDC"}
                  <small>{date(row.updatedAt)}</small>
                </td>
                <td>
                  {row.report
                    ? `${row.report.counts.present}/${row.report.counts.total} chỉ tiêu`
                    : `${row.collection!.notice_count} thông báo`}
                </td>
                <td>
                  <Badge
                    status={
                      row.status === "approved"
                        ? "approved"
                        : row.status === "rejected"
                          ? "rejected"
                          : undefined
                    }
                  >
                    {row.status === "approved"
                      ? row.report && !row.report.dataset_approved
                        ? "Các chỉ tiêu nền đã duyệt"
                        : "Đã duyệt"
                      : row.status === "rejected"
                        ? "Đã từ chối"
                        : "Chờ duyệt"}
                  </Badge>
                </td>
                <td>
                  <div className="report-row-actions">
                    {row.report && (
                      <button
                        className="text-button delete-run-button"
                        aria-label={`Xóa lượt xử lý #${row.report.run_id}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onDelete(row.report!);
                        }}
                      >
                        <Trash2 size={15} /> Xóa
                      </button>
                    )}
                    <button
                      className="text-button"
                      aria-label={`Kiểm tra ${row.kind === "financial" ? "BCTC" : "cổ tức"} ${row.ticker} ${row.endYear}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onReview(row);
                      }}
                    >
                      Kiểm tra{" "}
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!loading && !rows.length && (
          <div className="empty">Không có báo cáo phù hợp bộ lọc.</div>
        )}
      </div>
    </section>
  );
}
