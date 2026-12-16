import { useState, type CSSProperties } from "react";
import { statementLabel } from "../formatting";
import type { Line, Statement } from "../types";

/** Tìm tên/mã không dấu chỉ lọc dòng hiển thị, không thay đổi dữ liệu hay phạm vi xuất. */
export function filterStatementLines(lines: Line[], query: string): Line[] {
  const normalize = (text: string) =>
    text
      .normalize("NFD")
      .replace(/\p{M}/gu, "")
      .replace(/[đĐ]/g, "d")
      .toLowerCase();
  const words = normalize(query).trim().split(/\s+/).filter(Boolean);
  return lines.filter((line) =>
    words.every((word) =>
      normalize(`${line.code} ${line.label}`).includes(word),
    ),
  );
}
export function StatementTable({
  statement,
  approvedOnly,
  onSelect,
}: {
  statement: Statement;
  approvedOnly: boolean;
  onSelect: (line: Line, statement: Statement, columnIndex: number) => void;
}) {
  const [query, setQuery] = useState("");
  const lines = filterStatementLines(statement.lines, query);
  return (
    <>
      <div className="statement-search">
        <label>
          Tìm dòng trong bảng
          <input
            type="search"
            aria-label="Tìm dòng trong bảng"
            placeholder="Mã hoặc tên chỉ tiêu, có thể gõ không dấu"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <span role="status">
          {lines.length}/{statement.lines.length} dòng
        </span>
        {query && (
          <button className="text-button" onClick={() => setQuery("")}>
            Xóa tìm kiếm
          </button>
        )}
      </div>
      <div className="table-note">
        Đơn vị tiền nguồn:{" "}
        {statement.metadata.unit_evidence?.unit || "Chưa xác định"} · Số hiển
        thị giữ nguyên chuỗi nguồn; đơn vị tiền không áp cho EPS.
        {statement.metadata.applicable === false && (
          <strong>
            {" "}
            Bảng này không áp dụng theo phương pháp LCTT đã xác định.
          </strong>
        )}
      </div>
      <div
        className="table-scroll data-table-scroll"
        role="region"
        tabIndex={0}
        aria-label={`Bảng ${statement.key}`}
      >
        <table
          className="financial-table statement-table"
          style={
            { "--statement-columns": statement.columns.length } as CSSProperties
          }
        >
          <colgroup>
            <col className="statement-code-column" />
            <col />
            {statement.columns.map((column) => (
              <col key={column.position} className="statement-value-column" />
            ))}
          </colgroup>
          <thead>
            <tr>
              <th scope="col">Mã</th>
              <th scope="col">Chỉ tiêu</th>
              {statement.columns.map((c) => (
                <th scope="col" key={c.position} className="numeric">
                  {c.label}
                  <small>
                    {c.fiscal_year || "Chưa rõ kỳ"}
                    {c.as_of_date ? ` · ${c.as_of_date}` : ""}
                  </small>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {lines.map((line) => (
              <tr key={line.position}>
                <td
                  className="row-code"
                  title={
                    line.code_origin === "business_label"
                      ? "Mã chuẩn hóa từ tên chỉ tiêu"
                      : undefined
                  }
                >
                  {line.code.startsWith("NOTE") ? "—" : line.code}
                </td>
                <th scope="row">
                  {statementLabel(line.label)}
                  {line.label_match === "approximate_requires_review" && (
                    <small className="support-text">
                      Tên chỉ tiêu gần khớp; cần đối chiếu PDF.
                    </small>
                  )}
                </th>
                {statement.columns.map((column, index) => {
                  const cell = (
                    approvedOnly ? line.reviewed_cells : line.cells
                  )[index];
                  const missing =
                    cell === null || cell === undefined || cell === "";
                  const explanation = approvedOnly
                    ? "Chưa có giá trị đã duyệt"
                    : "Trống trong nguồn";
                  return (
                    <td key={index} className="numeric">
                      <button
                        className="amount-button"
                        aria-label={`Xem nguồn ${statementLabel(line.label)} · ${column.label}`}
                        title={missing ? explanation : undefined}
                        onClick={() => onSelect(line, statement, index)}
                      >
                        {missing ? "—" : cell}
                      </button>
                      {missing && <small>{explanation}</small>}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
        {!lines.length && (
          <p className="empty">
            {query
              ? "Không có dòng khớp từ khóa. Xóa tìm kiếm để xem toàn bộ bảng."
              : "Bảng chưa có dòng dữ liệu."}
          </p>
        )}
      </div>
    </>
  );
}
