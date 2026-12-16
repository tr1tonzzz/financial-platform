import type { Correction, Metric } from "../types";
import { money } from "../formatting";

export function CorrectionEditor({
  metric,
  correction,
  onChange,
}: {
  metric: Metric;
  correction: Correction | null;
  onChange: (correction: Correction | null) => void;
}) {
  return (
    <div className="correction-editor">
      <label className="confirmation">
        <input
          type="checkbox"
          checked={correction !== null}
          onChange={(e) =>
            onChange(
              e.target.checked
                ? { value: metric.value ?? "", reason: "" }
                : null,
            )
          }
        />
        Sửa số đọc sai
      </label>
      <p>
        Số máy trích: {money(metric.extracted_value)} VND · Số đang dùng:{" "}
        {money(metric.value)} VND
      </p>
      {correction && (
        <>
          <label>
            Số đúng (VND, số nguyên không dấu phân nhóm)
            <input
              inputMode="text"
              value={correction.value}
              onChange={(e) =>
                onChange({ ...correction, value: e.target.value })
              }
            />
          </label>
          <label>
            Lý do sửa
            <textarea
              value={correction.reason}
              onChange={(e) =>
                onChange({ ...correction, reason: e.target.value })
              }
              rows={2}
              maxLength={2000}
            />
          </label>
        </>
      )}
    </div>
  );
}
