import { useState } from "react";
import { getAuthenticatedUsername, post } from "../api";
import { CorrectionEditor } from "./CorrectionEditor";
import type { Correction, Metric, Review } from "../types";
export function ReviewForm({
  metric,
  onSaved,
}: {
  metric: Metric;
  onSaved: () => void;
}) {
  const [correction, setCorrection] = useState<Correction | null>(null);
  const invalid =
    correction !== null &&
    (!/^-?\d{1,30}$/.test(correction.value) || !correction.reason.trim());
  const reviewer = getAuthenticatedUsername() ?? "";
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  async function submit(decision: "approved" | "rejected") {
    if (
      saving ||
      !metric.id ||
      !reviewer.trim() ||
      !reason.trim() ||
      (decision === "approved" &&
        (!confirmed || invalid || (metric.value === null && !correction)))
    )
      return;
    setError("");
    setSaving(true);
    try {
      await post<Review>(`/candidates/${metric.id}/reviews`, {
        decision,
        reviewer,
        reason,
        expected_revision: metric.review_revision,
        ...(decision === "approved" && correction ? { correction } : {}),
      });
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }
  return (
    <section className="review-form">
      <h3>{metric.review ? "Sửa và duyệt lại chỉ tiêu" : "Duyệt chỉ tiêu"}</h3>
      <p>
        Đối chiếu với nguồn trước khi duyệt. Mỗi quyết định lưu người thực hiện
        và lý do.
      </p>
      <fieldset disabled={saving}>
        <CorrectionEditor
          metric={metric}
          correction={correction}
          onChange={(value) => {
            setCorrection(value);
            setConfirmed(false);
            setError("");
          }}
        />
        <label>
          Người duyệt
          <input value={reviewer} readOnly maxLength={120} />
        </label>
        <label>
          Lý do / kết quả đối chiếu
          <textarea
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            maxLength={2000}
            rows={3}
            placeholder="Ghi căn cứ đối chiếu với chứng từ nguồn"
          />
        </label>
        <label className="confirmation">
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(e) => setConfirmed(e.target.checked)}
          />
          Tôi đã đối chiếu số, đơn vị, kỳ và phạm vi với nguồn.
        </label>
        {error && (
          <div role="alert" className="error">
            {error}
          </div>
        )}
        <div className="review-actions">
          <button
            className="button primary"
            disabled={
              saving ||
              !metric.id ||
              (metric.value === null && !correction) ||
              invalid ||
              !confirmed ||
              !reviewer.trim() ||
              !reason.trim()
            }
            onClick={() => submit("approved")}
          >
            {correction
              ? "Lưu số sửa và duyệt lại"
              : metric.review
                ? "Duyệt lại giá trị"
                : "Duyệt giá trị"}
          </button>
          <button
            className="button"
            disabled={
              saving || !metric.id || !reviewer.trim() || !reason.trim()
            }
            onClick={() => submit("rejected")}
          >
            Từ chối
          </button>
        </div>
      </fieldset>
      <small>
        Mỗi lần lưu tạo revision mới, giữ số máy trích và lịch sử trước đó. Bộ
        dữ liệu đã duyệt cần được duyệt lại sau thay đổi chỉ tiêu.
      </small>
    </section>
  );
}
