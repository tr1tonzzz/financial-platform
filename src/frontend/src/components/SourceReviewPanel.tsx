import { useEffect, useRef, useState } from "react";
import { ExternalLink } from "lucide-react";
import { apiUrl } from "../api";
import { safeLink } from "../formatting";
import { tableName } from "../display";
import type { CellCorrection, Metric, Report, ReviewTarget } from "../types";

export function SourceReviewPanel({
  report,
  metric,
  corrections = {},
  onCorrection,
  target,
  onEditingChange,
}: {
  report: Report;
  metric?: Metric | null;
  corrections?: Record<string, CellCorrection>;
  onCorrection?: (key: string, change: CellCorrection | null) => void;
  target?: ReviewTarget | null;
  onEditingChange?: (editing: boolean) => void;
}) {
  const targetRow = useRef<HTMLTableRowElement>(null);
  const [tableKey, setTableKey] = useState(
    target?.statement_key ||
      metric?.evidence.evidence?.statement_key ||
      report.statements[0]?.key ||
      "",
  );
  const [editing, setEditing] = useState<{
    key: string;
    item: CellCorrection;
    label: string;
  } | null>(null);
  const [focusedOnly, setFocusedOnly] = useState(true);
  const focus = target?.statement_key
    ? target
    : metric?.evidence.evidence
      ? {
          statement_key: metric.evidence.evidence.statement_key,
          row_position: metric.evidence.evidence.row_position as
            number | undefined,
          column_position: metric.evidence.evidence.columns?.[0]?.position,
        }
      : null;
  useEffect(() => {
    onEditingChange?.(Boolean(editing));
  }, [editing, onEditingChange]);
  useEffect(() => () => onEditingChange?.(false), [onEditingChange]);
  useEffect(() => {
    const key = focus?.statement_key;
    if (key && report.statements.some((s) => s.key === key)) {
      setTableKey(key);
      setFocusedOnly(true);
    }
  }, [
    focus?.statement_key,
    focus?.row_position,
    focus?.column_position,
    report.run_id,
  ]);
  useEffect(() => {
    // Chỉ cuộn bảng nguồn đến dòng đã ghi nhận mà người duyệt chọn.
    targetRow.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [focus?.statement_key, focus?.row_position, tableKey]);
  const table = report.statements.find((s) => s.key === tableKey);
  const focusedRow =
    table?.key === focus?.statement_key
      ? table?.lines.find((line) => line.position === focus?.row_position)
      : undefined;
  const visibleLines =
    focusedOnly && focusedRow ? [focusedRow] : table?.lines || [];
  const page = metric?.evidence.evidence?.pdf_page_index;
  const disclosureUrl = safeLink(report.source.disclosure_url);
  const pdf = report.pipeline.startsWith("rdp_")
    ? null
    : report.pipeline.startsWith("ssc_")
      ? report.has_attachment
        ? apiUrl(`/reports/${report.run_id}/source?attachment=true`)
        : null
      : apiUrl(`/reports/${report.run_id}/source`);
  return (
    <section className="source-comparison">
      {report.pipeline.startsWith("rdp_") && (
        <p className="notice">
          {report.dataset_approved
            ? "Người điều hành đã đối chiếu bộ bảng RDP với công bố trên SSC."
            : "Mở công bố trên SSC, đối chiếu bảng với PDF và ghi kết quả đối chiếu trước khi duyệt."}
        </p>
      )}
      <div className="source-links">
        <strong>Chứng từ để đối chiếu</strong>
        {disclosureUrl && (
          <a
            className="button"
            href={disclosureUrl}
            target="_blank"
            rel="noreferrer"
          >
            Mở công bố và PDF trên SSC <ExternalLink size={16} />
          </a>
        )}
        {pdf && (
          <a
            className="button"
            href={`${pdf}${page === undefined ? "" : `#page=${page + 1}`}`}
            target="_blank"
            rel="noreferrer"
          >
            Mở PDF{page === undefined ? "" : ` · trang ${page + 1}`}
            <ExternalLink size={14} />
          </a>
        )}
        <a
          className="text-button"
          href={apiUrl(`/reports/${report.run_id}/source`)}
          target="_blank"
          rel="noreferrer"
        >
          Bản nguồn đã lưu
          <ExternalLink size={14} />
        </a>
        {safeLink(report.source.url) && (
          <a
            className="text-button"
            href={safeLink(report.source.url)}
            target="_blank"
            rel="noreferrer"
          >
            Website nguồn
            <ExternalLink size={14} />
          </a>
        )}
      </div>
      <div className={`source-comparison-grid ${table ? "has-table" : ""}`}>
        {table && (
          <div className="source-table-panel">
            <label>
              Bảng nguồn
              <select
                value={tableKey}
                disabled={editing !== null}
                onChange={(e) => {
                  setTableKey(e.target.value);
                  setEditing(null);
                }}
              >
                {report.statements.map((s) => (
                  <option key={s.key} value={s.key}>
                    {tableName(s.key)}
                    {s.metadata.applicable === false ? " · không áp dụng" : ""}
                  </option>
                ))}
              </select>
            </label>
            <p>
              Đơn vị nguồn: {table.metadata.unit_evidence?.unit || "Chưa rõ"}.
              Giữ nguyên công thức và số gốc để đối chiếu.
              {onCorrection &&
                " Chọn ô để đề xuất sửa; số nguồn không bị ghi đè."}
            </p>
            {focusedRow && (
              <div className="source-focus-note" role="status">
                <p>
                  Đang đối chiếu: {table.key} · dòng {focusedRow.code} ·{" "}
                  {focus?.column_position === undefined
                    ? "Các cột nguồn"
                    : table.columns[focus.column_position]?.label}
                  . Chọn “Sửa ô” để nhập số đối chiếu và lý do.
                </p>
                <label>
                  <input
                    type="checkbox"
                    checked={focusedOnly}
                    onChange={(e) => setFocusedOnly(e.target.checked)}
                  />{" "}
                  Chỉ hiện dòng đang đối chiếu
                </label>
              </div>
            )}
            <div
              className={`table-scroll source-table-scroll ${focusedOnly && focusedRow ? "source-table-focused" : ""}`}
              role="region"
              tabIndex={0}
              aria-label="Bảng nguồn để đối chiếu thủ công"
            >
              <table>
                <thead>
                  <tr>
                    <th>Mã</th>
                    <th>Tên dòng trong nguồn</th>
                    {table.columns.map((c) => (
                      <th key={c.position}>{c.label}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {visibleLines.map((line) => (
                    <tr
                      key={line.position}
                      ref={
                        focusedRow?.position === line.position
                          ? targetRow
                          : undefined
                      }
                      className={
                        focusedRow?.position === line.position ? "selected" : ""
                      }
                    >
                      <td
                        title={
                          line.code_origin === "business_label"
                            ? "Mã chuẩn hóa từ tên chỉ tiêu"
                            : undefined
                        }
                      >
                        {line.code.startsWith("NOTE") ? "—" : line.code}
                      </td>
                      <td>
                        {line.label}
                        {line.label_match === "approximate_requires_review" && (
                          <small className="support-text">
                            Tên chỉ tiêu gần khớp; cần đối chiếu PDF.
                          </small>
                        )}
                      </td>
                      {line.cells.map((raw, column) => {
                        const key = `${table.key}:${line.position}:${column}`;
                        const previous =
                          corrections[key] ||
                          report.dataset_review?.cell_corrections?.[key];
                        return (
                          <td
                            key={column}
                            className={
                              focusedRow?.position === line.position &&
                              focus?.column_position === column
                                ? "source-focus-cell"
                                : undefined
                            }
                          >
                            <span>{raw || "—"}</span>
                            {previous && (
                              <small className="correction-value">
                                {corrections[key]
                                  ? "Đề xuất sửa:"
                                  : report.dataset_approved
                                    ? "Số đã sửa:"
                                    : "Số sửa ở lần duyệt trước:"}{" "}
                                {previous.value}
                              </small>
                            )}
                            {onCorrection &&
                              table.metadata.applicable !== false &&
                              (/^\d+[a-zA-Z]?$/.test(line.code) ||
                                (report.pipeline.startsWith("rdp_") &&
                                  /^r\d+$/.test(line.code) &&
                                  line.cells.some(Boolean)) ||
                                (table.statement_type === "eps_note" &&
                                  /^NOTE\d+$/.test(line.code))) && (
                                <button
                                  className="text-button"
                                  disabled={editing !== null}
                                  aria-label={`Sửa ô ${table.key} dòng ${line.code} cột ${column + 1}`}
                                  onClick={() =>
                                    setEditing({
                                      key,
                                      label: `${line.label} · ${table.columns[column]?.label}`,
                                      item: previous || {
                                        statement_key: table.key,
                                        row_position: line.position,
                                        column_position: column,
                                        value: raw,
                                        reason: "",
                                      },
                                    })
                                  }
                                >
                                  Sửa ô
                                </button>
                              )}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {editing && (
              <div className="cell-editor">
                <strong>{editing.label}</strong>
                <label>
                  Số đúng theo đơn vị và định dạng nguồn
                  <input
                    value={editing.item.value}
                    onChange={(e) =>
                      setEditing({
                        ...editing,
                        item: { ...editing.item, value: e.target.value },
                      })
                    }
                  />
                </label>
                <small>
                  Ví dụ: 1234567 hoặc 1,234,567; dấu chấm thập phân dùng cho
                  EPS. Số âm: -123 hoặc (123).
                </small>
                <label>
                  Lý do sửa
                  <textarea
                    value={editing.item.reason}
                    onChange={(e) =>
                      setEditing({
                        ...editing,
                        item: { ...editing.item, reason: e.target.value },
                      })
                    }
                    rows={2}
                  />
                </label>
                <div className="review-actions">
                  <button
                    className="button primary"
                    disabled={
                      !editing.item.value.trim() || !editing.item.reason.trim()
                    }
                    onClick={() => {
                      onCorrection?.(editing.key, editing.item);
                      setEditing(null);
                    }}
                  >
                    Ghi nhận số sửa để duyệt
                  </button>
                  <button
                    className="button"
                    onClick={() => {
                      onCorrection?.(editing.key, null);
                      setEditing(null);
                    }}
                  >
                    Bỏ đề xuất sửa
                  </button>
                  <button className="button" onClick={() => setEditing(null)}>
                    Đóng
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
        {pdf && (
          <div className="source-pdf">
            <iframe
              key={`${pdf}-${page ?? 0}`}
              title={`PDF nguồn ${report.ticker} ${report.fiscal_year}`}
              src={`${pdf}${page === undefined ? "" : `#page=${page + 1}`}`}
            />
            <small>
              PDF và bảng SSC là hai chứng từ riêng. Nếu khác nhau, ghi rõ căn
              cứ và lý do sửa.
            </small>
          </div>
        )}
      </div>
    </section>
  );
}
