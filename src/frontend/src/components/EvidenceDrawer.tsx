import React, { useEffect, useRef } from "react";
import { ExternalLink, X } from "lucide-react";
import { apiUrl } from "../api";
import { money, safeLink } from "../formatting";
import { date } from "../display";
import type { EvidenceSelection, Report } from "../types";
import { Badge } from "./Badge";
import { ReviewForm } from "./ReviewForm";

export function EvidenceDrawer({
  proof,
  report,
  canReview,
  approvedOnly = false,
  onClose,
  onSaved,
}: {
  proof: EvidenceSelection;
  report: Report;
  canReview: boolean;
  approvedOnly?: boolean;
  onClose: () => void;
  onSaved: () => void;
}) {
  const openButton = useRef<HTMLElement | null>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const dialog = useRef<HTMLElement>(null);
  useEffect(() => {
    openButton.current = document.activeElement as HTMLElement;
    closeButton.current?.focus();
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
      if (event.key === "Tab") {
        const nodes = Array.from(
          dialog.current?.querySelectorAll<HTMLElement>(
            'button:not(:disabled), a[href], input:not(:disabled), textarea:not(:disabled), select:not(:disabled), summary, [tabindex="0"]',
          ) || [],
        );
        const first = nodes[0],
          last = nodes[nodes.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last?.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first?.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = previous;
      document.removeEventListener("keydown", onKey);
      openButton.current?.focus();
    };
  }, [onClose]);
  return (
    <div className="overlay" onClick={() => onClose()}>
      <aside
        ref={dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby="evidence-title"
        className="evidence-drawer"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="drawer-heading">
          <div>
            <div className="eyebrow">Truy xuất nguồn</div>
            <h2 id="evidence-title">
              {proof.metric?.label || proof.line?.label}
            </h2>
            <p>
              {report.ticker} · {report.fiscal_year} · Hợp nhất · #
              {report.run_id}
            </p>
          </div>
          <button
            ref={closeButton}
            className="source-button"
            aria-label="Đóng nguồn"
            onClick={() => onClose()}
          >
            <X />
          </button>
        </div>
        <Badge
          status={
            proof.metric?.review_status ||
            (proof.statement?.review_status === "approved"
              ? "approved"
              : undefined)
          }
        />
        {proof.metric && (
          <>
            <div className="source-value">
              <small>
                {approvedOnly ? "Giá trị đã duyệt" : "Giá trị đang dùng"} · VND
              </small>
              <strong>
                {money(
                  approvedOnly
                    ? proof.metric.approved_value
                    : proof.metric.value,
                )}
              </strong>
              {approvedOnly && proof.metric.approved_value === null && (
                <p>
                  Chưa có giá trị đã duyệt. Số đang dùng để kiểm tra:{" "}
                  {money(proof.metric.value)} VND.
                </p>
              )}
              {proof.metric.value !== proof.metric.extracted_value && (
                <p>
                  Số máy trích ban đầu: {money(proof.metric.extracted_value)}{" "}
                  VND
                </p>
              )}
              {proof.metric.reason && <p>Lý do: {proof.metric.reason}</p>}
            </div>
            <h3>Định nghĩa chỉ tiêu</h3>
            <p>{proof.metric.definition}</p>
            <h3>Ngữ cảnh và số gốc</h3>
            <dl>
              <dt>Tên dòng nguồn</dt>
              <dd>
                {proof.metric.evidence.evidence?.row_label ||
                  proof.metric.label}
              </dd>
              <dt>Mã dòng</dt>
              <dd>
                {proof.metric.evidence.evidence?.row_code || "Chưa ghi nhận"}
              </dd>
              <dt>Giá trị nguồn</dt>
              <dd>
                {proof.metric.evidence.evidence?.raw_value ?? "Thiếu / chưa rõ"}
              </dd>
              <dt>Đơn vị nguồn</dt>
              <dd>{proof.metric.evidence.evidence?.raw_unit || "Chưa rõ"}</dd>
              <dt>Vị trí</dt>
              <dd>
                {proof.metric.evidence.evidence?.statement_key ||
                  (proof.metric.evidence.evidence?.pdf_page_index !== undefined
                    ? `Trang PDF ${proof.metric.evidence.evidence.pdf_page_index + 1}`
                    : "Chưa xác định")}
              </dd>
              <dt>Cột / kỳ</dt>
              <dd>
                {proof.metric.evidence.evidence?.columns
                  ?.map((c) => c.label)
                  .join(" · ") ||
                  proof.metric.evidence.as_of_date ||
                  `${proof.metric.evidence.period_start || ""} → ${proof.metric.evidence.period_end || ""}`}
              </dd>
              <dt>Cách trích</dt>
              <dd>
                {proof.metric.evidence.evidence?.extraction_method ||
                  report.pipeline}
              </dd>
            </dl>
          </>
        )}
        {proof.line && (
          <>
            {proof.columnIndex !== undefined && (
              <div className="source-value">
                <small>
                  Ô đã chọn ·{" "}
                  {proof.statement?.columns[proof.columnIndex]?.label}
                </small>
                <strong>
                  {(approvedOnly
                    ? proof.line.reviewed_cells
                    : proof.line.cells)[proof.columnIndex] || "—"}
                </strong>
                <p>
                  {approvedOnly
                    ? "Giá trị đã duyệt"
                    : "Số đang dùng để kiểm tra"}{" "}
                  · {report.ticker} · #{report.run_id}
                </p>
              </div>
            )}
            <h3>Dòng trong bảng nguồn</h3>
            <dl>
              <dt>Bảng / mã dòng</dt>
              <dd>
                {proof.statement?.key} / {proof.line.code || "Không có mã"}
              </dd>
              <dt>Vị trí dòng</dt>
              <dd>{proof.line.position + 1}</dd>
              {proof.line.cells.map((cell, i) => (
                <React.Fragment key={i}>
                  <dt>
                    {proof.statement?.columns[i]?.label || `Cột ${i + 1}`}
                  </dt>
                  <dd>{cell || "Trống trong nguồn"}</dd>
                </React.Fragment>
              ))}
              <dt>Đơn vị</dt>
              <dd>
                {proof.line.unit_kind === "per_share"
                  ? "Theo cổ phiếu · không áp đơn vị tiền tổng"
                  : proof.line.unit_kind === "shares"
                    ? "Cổ phiếu"
                    : proof.statement?.metadata.unit_evidence?.unit ||
                      "Chưa rõ"}
              </dd>
            </dl>
          </>
        )}
        <h3>Chứng từ & phiên bản</h3>
        <p className="hash">SHA-256 · {report.sha256}</p>
        <a
          className="button primary"
          target="_blank"
          rel="noreferrer"
          href={`${apiUrl(`/reports/${report.run_id}/source`)}${proof.metric?.evidence.evidence?.pdf_page_index !== undefined ? `#page=${proof.metric.evidence.evidence.pdf_page_index + 1}` : ""}`}
        >
          {report.pipeline.startsWith("ssc_")
            ? "Mở dữ liệu bảng SSC đã lưu"
            : report.pipeline.startsWith("rdp_")
              ? "Mở dữ liệu bảng SSC RDP (JSON)"
              : "Mở PDF tại trang nguồn"}{" "}
          <ExternalLink size={16} />
        </a>
        {safeLink(report.source.disclosure_url) && (
          <a
            className="button attachment-link"
            href={safeLink(report.source.disclosure_url)}
            target="_blank"
            rel="noreferrer"
          >
            Mở công bố và PDF trên SSC <ExternalLink size={16} />
          </a>
        )}
        {!report.pipeline.startsWith("rdp_") && report.has_attachment && (
          <a
            className="button attachment-link"
            target="_blank"
            rel="noreferrer"
            href={apiUrl(`/reports/${report.run_id}/source?attachment=true`)}
          >
            Mở PDF đính kèm <ExternalLink size={16} />
          </a>
        )}
        {safeLink(report.source.url) && (
          <a
            className="text-button original-link"
            href={safeLink(report.source.url)}
            target="_blank"
            rel="noreferrer"
          >
            Tra cứu tại website nguồn <ExternalLink size={14} />
          </a>
        )}
        {proof.metric && canReview && (
          <ReviewForm
            key={`${proof.metric.id}:${proof.metric.review_revision}`}
            metric={proof.metric}
            onSaved={onSaved}
          />
        )}
        {proof.metric && proof.metric.reviews.length > 0 && (
          <section className="review-history">
            <h3>Lịch sử quyết định</h3>
            {[...proof.metric.reviews].reverse().map((r) => (
              <div key={r.id}>
                <Badge status={r.decision} />
                <strong>{r.reviewer}</strong>
                <small>{date(r.created_at)}</small>
                <p>{r.reason}</p>
                {r.change && (
                  <p>
                    Số trước: {money(r.change.before)} → số sau:{" "}
                    {money(r.change.after)} VND. Lý do sửa: {r.change.reason}
                  </p>
                )}
              </div>
            ))}
          </section>
        )}
        <div className="notice">
          <span>
            Chỉ quyết định của người vận hành mới xác nhận chỉ tiêu đã duyệt.
            Bảng nguồn được giữ nguyên để đối chiếu.
          </span>
        </div>
        <details>
          <summary>Chi tiết trích xuất</summary>
          <pre>
            {JSON.stringify(proof.metric?.evidence || proof.line, null, 2)}
          </pre>
        </details>
      </aside>
    </div>
  );
}
