import { useState, useEffect, useRef } from "react";
import { getAuthenticatedUsername, post } from "../api";
import type {
  CellCorrection,
  Correction,
  Metric,
  Report,
  ReviewFocus,
  ReviewTarget,
} from "../types";
import { SourceReviewPanel } from "./SourceReviewPanel";
import { CorrectionEditor } from "./CorrectionEditor";

export function ReportReviewForm({
  report,
  onSaved,
  focus,
  onPendingChange,
}: {
  report: Report;
  onSaved: () => void;
  focus?: ReviewFocus;
  onPendingChange?: (pending: boolean) => void;
}) {
  const [open, setOpen] = useState(Boolean(focus));
  const panel = useRef<HTMLElement>(null);
  const appliedFocus = useRef<number | null>(null);
  const [sourceFocus, setSourceFocus] = useState<ReviewTarget | null>(
    focus?.target || null,
  );
  const [sourceEditing, setSourceEditing] = useState(false);
  const reviewer = getAuthenticatedUsername() ?? "";
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const isRdp = report.pipeline === "rdp_json_statements_v1";
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [sourceMetric, setSourceMetric] = useState<Metric | null>(null);
  const [corrections, setCorrections] = useState<Record<string, Correction>>(
    {},
  );
  const [cellCorrections, setCellCorrections] = useState<
    Record<string, CellCorrection>
  >({});
  useEffect(() => {
    if (!focus || appliedFocus.current === focus.request) return;
    if (sourceEditing) {
      setError(
        "Ô đang sửa chưa được ghi nhận. Ghi nhận đề xuất hoặc đóng ô trước khi chuyển vị trí đối chiếu.",
      );
      return;
    }
    appliedFocus.current = focus.request;
    setError("");
    setOpen(true);
    setConfirmed(false);
    setSourceFocus(focus.target);
    setSourceMetric(
      report.metrics.find((m) => m.metric_code === focus.target.metric_code) ||
        null,
    );
    panel.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, [focus?.request, report.run_id, sourceEditing]);
  useEffect(() => {
    onPendingChange?.(
      Boolean(
        reason.trim() ||
        sourceEditing ||
        Object.keys(corrections).length ||
        Object.keys(cellCorrections).length,
      ),
    );
  }, [reason, sourceEditing, corrections, cellCorrections, onPendingChange]);
  useEffect(() => () => onPendingChange?.(false), [onPendingChange]);
  function clearDraft() {
    setCorrections({});
    setCellCorrections({});
    setReason("");
    setSourceEditing(false);
    setConfirmed(false);
    setError("");
    setOpen(false);
  }
  const incomplete =
    !report.counts.total ||
    report.metrics.length !== report.counts.total ||
    report.metrics.some((metric) => {
      const proof = metric.evidence.evidence;
      if (!metric.id || !proof) return true;
      const hasCellCorrection = proof.columns?.some((column) =>
        Boolean(
          cellCorrections[
            `${proof.statement_key}:${proof.row_position}:${column.position}`
          ]?.value,
        ),
      );
      return (
        metric.value === null &&
        !corrections[String(metric.id)]?.value &&
        !hasCellCorrection
      );
    });
  const invalid = Object.values(corrections).some(
    (c) => !/^-?\d{1,30}$/.test(c.value) || !c.reason.trim(),
  );
  const checks = report.processing.balance_checks as
    { status: string }[] | null;
  async function approve() {
    setSaving(true);
    setError("");
    try {
      await post(`/reports/${report.run_id}/reviews`, {
        reviewer,
        reason,
        confirm_rdp_source: isRdp && confirmed,
        corrections,
        cell_corrections: Object.values(cellCorrections),
        expected_revisions: Object.fromEntries(
          report.metrics.map((m) => [String(m.id), m.review_revision]),
        ),
      });
      clearDraft();
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }
  function changeMetric(metric: Metric, correction: Correction | null) {
    setConfirmed(false);
    setCorrections((previous) => {
      const next = { ...previous };
      if (correction) next[String(metric.id)] = correction;
      else delete next[String(metric.id)];
      return next;
    });
  }
  return (
    <section className="panel dataset-review" ref={panel}>
      <div className="panel-heading">
        <div>
          <h2>Duyệt bộ dữ liệu</h2>
          <p>
            Đối chiếu chứng từ, sửa số đọc sai và duyệt bản dữ liệu đang chọn.
          </p>
        </div>
        <button
          className="button primary"
          disabled={saving}
          onClick={() => setOpen(!open)}
        >
          {report.dataset_approved
            ? "Đối chiếu / sửa và duyệt lại"
            : "Đối chiếu và duyệt toàn bộ"}
        </button>
      </div>
      {report.dataset_review && (
        <div className="table-note">
          {report.dataset_approved
            ? "Đã duyệt bởi"
            : "Quyết định trước cần kiểm tra lại:"}{" "}
          {report.dataset_review.reviewer} ·{" "}
          {new Date(report.dataset_review.created_at).toLocaleString("vi-VN")} ·{" "}
          {report.dataset_review.reason}
        </div>
      )}
      {open && (
        <div className="batch-review-content">
          <p>
            {report.ticker} · {report.fiscal_year} · Bản #{report.run_id}. Số
            sửa là kết quả đối chiếu thủ công, được lưu riêng với số máy trích.
          </p>
          <SourceReviewPanel
            report={report}
            metric={sourceMetric}
            target={sourceFocus}
            onEditingChange={setSourceEditing}
            corrections={cellCorrections}
            onCorrection={(key, item) => {
              setConfirmed(false);
              setCellCorrections((previous) => {
                const next = { ...previous };
                if (item) next[key] = item;
                else delete next[key];
                return next;
              });
            }}
          />
          <h3>Đối chiếu và sửa các chỉ tiêu lõi</h3>
          <div className="batch-metrics">
            {report.metrics.map((metric) => (
              <div key={metric.metric_code}>
                <div className="batch-metric-heading">
                  <strong>{metric.label}</strong>
                  <button
                    className="text-button"
                    disabled={sourceEditing}
                    onClick={() => {
                      setSourceFocus(null);
                      setSourceMetric(metric);
                    }}
                  >
                    Xem vị trí nguồn
                  </button>
                </div>
                <CorrectionEditor
                  metric={metric}
                  correction={corrections[String(metric.id)] || null}
                  onChange={(value) => changeMetric(metric, value)}
                />
              </div>
            ))}
          </div>
          <div className="review-form batch-review-form">
            {incomplete && (
              <div className="notice">
                Có chỉ tiêu thiếu hoặc thiếu bằng chứng nguồn. Chỉ bổ sung số
                khi xác định được đúng vị trí nguồn.
              </div>
            )}
            {checks?.some((c) => c.status === "fail") && (
              <div className="notice">
                Bảng nguồn có chênh lệch phép cộng. Đối chiếu PDF và đề xuất sửa
                ô tương ứng; hệ thống kiểm tra lại bảng sau sửa trước khi lưu
                quyết định.
              </div>
            )}
            <label>
              Người duyệt
              <input value={reviewer} readOnly maxLength={120} />
            </label>
            <label>
              Lý do / kết quả đối chiếu toàn bộ
              <textarea
                rows={3}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                maxLength={2000}
              />
            </label>
            <label className="confirmation">
              <input
                type="checkbox"
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
              />
              {isRdp
                ? "Tôi đã đối chiếu các bảng và số sửa với đúng PDF của công bố trên SSC. Đây là BCTC hợp nhất đã kiểm toán, lập theo năm dương lịch và số tiền trong bảng RDP đã quy về VND."
                : "Tôi đã đối chiếu toàn bộ chỉ tiêu, bảng, các số đề xuất sửa, đơn vị, kỳ và phạm vi với chứng từ nguồn."}
            </label>
            {error && (
              <div className="error" role="alert">
                {error}
              </div>
            )}
            <div className="review-actions">
              <button
                className="button primary"
                disabled={
                  saving ||
                  incomplete ||
                  invalid ||
                  !confirmed ||
                  (isRdp && !report.source.disclosure_url) ||
                  !reviewer.trim() ||
                  !reason.trim()
                }
                onClick={approve}
              >
                {saving ? "Đang lưu…" : "Lưu số sửa và duyệt toàn bộ"}
              </button>
              <button className="button" disabled={saving} onClick={clearDraft}>
                Hủy
              </button>
            </div>
            <small>
              {Object.keys(corrections).length} chỉ tiêu và{" "}
              {Object.keys(cellCorrections).length} ô bảng đề xuất sửa. Số nguồn
              gốc được giữ nguyên.
            </small>
          </div>
        </div>
      )}
    </section>
  );
}
