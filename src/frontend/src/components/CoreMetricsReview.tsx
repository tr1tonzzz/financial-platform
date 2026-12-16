import { useEffect, useRef, useState } from "react";
import { getAuthenticatedUsername, post } from "../api";
import { CorrectionEditor } from "./CorrectionEditor";
import type { Correction, Report } from "../types";

export function CoreMetricsReview({
  report,
  onSaved,
}: {
  report: Report;
  onSaved: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [corrections, setCorrections] = useState<Record<string, Correction>>(
    {},
  );
  const invalid = Object.values(corrections).some(
    (c) => !/^-?\d{1,30}$/.test(c.value) || !c.reason.trim(),
  );
  const [open, setOpen] = useState(false);
  const reviewer = getAuthenticatedUsername() ?? "";
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const complete =
    report.counts.total > 0 &&
    report.metrics.length === report.counts.total &&
    report.metrics.every(
      (m) =>
        m.id &&
        (m.value !== null || corrections[String(m.id)]?.value) &&
        m.evidence.evidence,
    );
  const approved =
    report.counts.total > 0 &&
    report.metrics.length === report.counts.total &&
    report.metrics.every((m) => m.review_status === "approved");
  useEffect(() => {
    if (open) dialog.current?.showModal();
    else dialog.current?.close();
  }, [open]);
  async function submit() {
    if (
      !complete ||
      invalid ||
      !confirmed ||
      saving ||
      !reviewer.trim() ||
      !reason.trim()
    )
      return;
    setSaving(true);
    setError("");
    try {
      await post(`/reports/${report.run_id}/metric-reviews`, {
        reviewer,
        reason,
        corrections,
        expected_revisions: Object.fromEntries(
          report.metrics.map((m) => [String(m.id), m.review_revision]),
        ),
      });
      setOpen(false);
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }
  return (
    <>
      <button
        className="button primary"
        disabled={saving}
        onClick={() => {
          setCorrections({});
          setConfirmed(false);
          setError("");
          setOpen(true);
        }}
      >
        {approved
          ? "Sửa và duyệt lại toàn bộ chỉ tiêu nền"
          : "Duyệt cả toàn bộ chỉ tiêu nền"}
      </button>
      <dialog
        ref={dialog}
        className="review-dialog"
        aria-labelledby="core-review-title"
        onCancel={(e) => {
          e.preventDefault();
          if (!saving) setOpen(false);
        }}
      >
        <div className="review-form">
          <h2 id="core-review-title">
            {approved
              ? "Sửa và duyệt lại toàn bộ chỉ tiêu nền"
              : "Duyệt cả toàn bộ chỉ tiêu nền"}
          </h2>
          <p>
            {report.ticker} · {report.fiscal_year} · Bản dữ liệu #
            {report.run_id}
          </p>
          <p>
            Ghi quyết định duyệt cho các chỉ tiêu nền đang hiển thị. Thao tác
            này không duyệt toàn bộ các bảng tài chính. Số máy trích và lịch sử
            cũ được giữ nguyên; sửa chỉ tiêu làm bộ dữ liệu đã duyệt cần được
            kiểm tra lại.
          </p>
          {!complete && (
            <div role="alert" className="notice">
              Chưa đủ các giá trị đích hoặc bằng chứng nguồn. Kiểm tra từng chỉ
              tiêu trước khi duyệt.
            </div>
          )}
          <fieldset disabled={saving}>
            <div className="batch-metrics">
              {report.metrics.map((metric) => (
                <section key={metric.metric_code}>
                  <strong>{metric.label}</strong>
                  <CorrectionEditor
                    metric={metric}
                    correction={corrections[String(metric.id)] || null}
                    onChange={(correction) => {
                      setConfirmed(false);
                      setCorrections((previous) => {
                        const next = { ...previous };
                        if (correction) next[String(metric.id)] = correction;
                        else delete next[String(metric.id)];
                        return next;
                      });
                    }}
                  />
                </section>
              ))}
            </div>
            <label>
              Người duyệt
              <input
                value={reviewer}
                disabled={saving}
                readOnly
                maxLength={120}
                placeholder="Tên người kiểm tra"
              />
            </label>
            <label>
              Lý do / kết quả đối chiếu
              <textarea
                value={reason}
                disabled={saving}
                onChange={(e) => setReason(e.target.value)}
                maxLength={2000}
                rows={3}
                placeholder="Ghi căn cứ đối chiếu các chỉ tiêu nền với chứng từ nguồn"
              />
            </label>
            <label className="confirmation">
              <input
                type="checkbox"
                checked={confirmed}
                disabled={saving || !complete}
                onChange={(e) => setConfirmed(e.target.checked)}
              />
              Tôi đã đối chiếu đủ các chỉ tiêu nền về số, đơn vị, kỳ và phạm vi
              với chứng từ nguồn.
            </label>
            {error && (
              <div role="alert" className="error">
                {error}
              </div>
            )}
            <div className="review-actions">
              <button
                className="button"
                disabled={saving}
                onClick={() => setOpen(false)}
              >
                Hủy
              </button>
              <button
                className="button primary"
                disabled={
                  saving ||
                  !complete ||
                  invalid ||
                  !confirmed ||
                  !reviewer.trim() ||
                  !reason.trim()
                }
                onClick={submit}
              >
                {saving
                  ? "Đang lưu…"
                  : approved || Object.keys(corrections).length
                    ? "Lưu và duyệt lại toàn bộ chỉ tiêu nền"
                    : "Xác nhận duyệt toàn bộ chỉ tiêu nền"}
              </button>
            </div>
          </fieldset>
        </div>
      </dialog>
    </>
  );
}
