import { useState } from "react";
import { Download } from "lucide-react";
import { post } from "../../api";
import type { AnalysisResult } from "../../analytics";

/** Tải về một tệp JSON gồm kết quả phân tích và ghi chú của người dùng. */
function download(
  kind: string,
  result: AnalysisResult,
  note: string,
  noteSnapshot: string | null,
) {
  const blob = new Blob(
    [
      JSON.stringify(
        {
          analysis: result,
          user_note: note,
          user_note_snapshot_id: noteSnapshot,
        },
        null,
        2,
      ),
    ],
    { type: "application/json" },
  );
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${kind}-${result.snapshot_id.slice(0, 12)}.json`;
  link.click();
  URL.revokeObjectURL(url);
}

/**
 * Nhận định, lưu và xuất lần phân tích. Ghi chú do trang cha giữ để không mất khi kết quả
 * được tính lại; noteSnapshot là mã lần phân tích mà ghi chú được viết cho. `selection` là
 * yêu cầu đã tạo `result`: server tính lại và chỉ lưu khi snapshot còn khớp.
 */
export function AnalysisNote({
  kind,
  result,
  selection,
  note,
  noteSnapshot,
  onNoteChange,
  onSaved,
}: {
  kind: string;
  result: AnalysisResult;
  selection: unknown;
  note: string;
  noteSnapshot: string | null;
  onNoteChange: (note: string, snapshot: string | null) => void;
  onSaved: () => void;
}) {
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  async function save() {
    setSaving(true);
    setMessage("");
    try {
      const saved = await post<{ id: number }>("/analyses", {
        selection,
        expected_snapshot: result.snapshot_id,
        note,
      });
      setMessage(`Đã lưu nhận định #${saved.id}.`);
      onSaved();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Không lưu được nhận định");
    } finally {
      setSaving(false);
    }
  }
  return (
    <section className="panel analysis-section">
      <h2>Nhận định và xuất lần phân tích</h2>
      <label>
        Nhận xét / câu hỏi cần đối chiếu
        {note && noteSnapshot !== result.snapshot_id && (
          <p className="analysis-note-context" role="status">
            Ghi chú này được viết cho lần phân tích trước. Kiểm tra lại nội dung
            sau khi đổi dữ liệu; bản xuất giữ mã lần phân tích gốc của ghi chú.
          </p>
        )}
        <textarea
          aria-label="Ghi chú phân tích"
          value={note}
          onChange={(e) =>
            onNoteChange(
              e.target.value,
              e.target.value ? result.snapshot_id : null,
            )
          }
          maxLength={5000}
        />
      </label>
      <div className="analysis-note-actions">
        <button
          className="button primary"
          disabled={saving || !note.trim() || !selection}
          onClick={save}
        >
          {saving ? "Đang lưu…" : "Lưu nhận định"}
        </button>
        <button
          className="button"
          onClick={() => download(kind, result, note, noteSnapshot)}
        >
          <Download size={15} />
          Xuất JSON và ghi chú
        </button>
      </div>
      {message && <p role="status">{message}</p>}
      <p className="support-text">
        Lưu giữ số liệu, công thức, nguồn và nhận định tại thời điểm này để mở
        lại đối chiếu khi có dữ liệu mới.
      </p>
      <details>
        <summary>Phạm vi của kết quả xuất</summary>
        {result.limitations.map((line) => (
          <p key={line} className="support-text">
            {line}
          </p>
        ))}
      </details>
    </section>
  );
}
