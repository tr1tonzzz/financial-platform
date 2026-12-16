import { useEffect, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import { get, remove } from "../api";
import type { Report, ReportSummary } from "../types";

export function DeleteRunDialog({
  run,
  onClose,
  onDeleted,
}: {
  run: ReportSummary;
  onClose: () => void;
  onDeleted: (runId: number) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    dialog.current?.showModal();
    const controller = new AbortController();
    get<Report>(`/reports/${run.run_id}`, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setReport(value);
      })
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => {
      controller.abort();
      previous?.focus();
    };
  }, [run.run_id]);

  async function submit() {
    if (!report || !confirmed || saving) return;
    setSaving(true);
    setError("");
    try {
      await remove(`/reports/${run.run_id}`, {
        expected_revisions: Object.fromEntries(
          report.metrics
            .filter((m) => m.id !== null)
            .map((m) => [String(m.id), m.review_revision]),
        ),
        expected_dataset_revision: report.dataset_review?.id ?? 0,
      });
      onDeleted(run.run_id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <dialog
      ref={dialog}
      className="delete-dialog"
      aria-labelledby="delete-run-title"
      onCancel={(e) => {
        e.preventDefault();
        if (!saving) onClose();
      }}
    >
      <h2 id="delete-run-title">Xóa lượt xử lý #{run.run_id}?</h2>
      <p>
        {run.ticker} · {run.fiscal_year} ·{" "}
        {run.source_format === "pdf" ? "Nguồn PDF" : "Bảng nguồn SSC"}
      </p>
      <p>
        Thao tác này xóa các chỉ tiêu, bảng dữ liệu và toàn bộ lịch sử duyệt của
        lượt xử lý này khỏi hệ thống. Không thể hoàn tác từ giao diện.
      </p>
      <p>
        Chứng từ nguồn, file kết quả đã sinh và các lượt xử lý khác được giữ
        lại. Chạy lại pipeline có thể tạo lại kết quả, nhưng không khôi phục
        lịch sử duyệt đã xóa.
      </p>
      {!report && !error && <p role="status">Đang kiểm tra lượt xử lý…</p>}
      {report && (
        <p>
          {report.counts.approved}/{report.counts.total} chỉ tiêu đã duyệt ·{" "}
          {report.dataset_reviews.length} quyết định duyệt bộ dữ liệu.
        </p>
      )}
      <label className="confirmation">
        <input
          type="checkbox"
          checked={confirmed}
          disabled={saving || !report}
          onChange={(e) => setConfirmed(e.target.checked)}
        />
        Tôi xác nhận xóa lượt xử lý này và lịch sử duyệt liên quan.
      </label>
      {error && (
        <div role="alert" className="error">
          {error}
        </div>
      )}
      <div className="review-actions">
        <button
          className="button"
          autoFocus
          disabled={saving}
          onClick={onClose}
        >
          Hủy
        </button>
        <button
          className="button danger"
          disabled={!report || !confirmed || saving}
          onClick={submit}
        >
          <Trash2 size={16} />
          {saving ? "Đang xóa…" : "Xóa lượt xử lý"}
        </button>
      </div>
    </dialog>
  );
}
