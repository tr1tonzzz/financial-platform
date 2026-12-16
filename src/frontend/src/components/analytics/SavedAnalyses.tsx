import { useEffect, useRef, useState } from "react";
import { apiUrl, get, remove } from "../../api";
import type { AnalysisResult } from "../../analytics";
import { ComparisonTable, YearTable } from "./MetricTables";
import { resultLabels } from "./values";

type Entry = {
  id: number;
  kind: "analysis" | "comparison";
  tickers: string[];
  snapshot_id: string;
  mode: string;
  baseline: string | null;
  years: number[];
  note: string;
  created_at: string;
};
type Opened = Entry & {
  analysis: AnalysisResult;
  current: {
    status: "unchanged" | "changed" | "unavailable";
    reason: string | null;
  };
};

/** Câu báo số hiện tại so với lúc lưu; server tính lại từ đúng lựa chọn đã lưu. */
const currentText: Record<string, string> = {
  unchanged: "Số liệu hiện tại vẫn khớp với lúc lưu.",
  data_changed:
    "Số liệu hoặc trạng thái duyệt đã đổi kể từ lúc lưu; bảng dưới là số tại thời điểm lưu.",
  formula_changed:
    "Công thức phân tích đã được cập nhật kể từ lúc lưu; bảng dưới là số tại thời điểm lưu.",
  selection_unavailable:
    "Không tính lại được (bản dữ liệu đã bị xóa hoặc không còn hợp lệ); bảng dưới là số đã lưu.",
};

const when = (value: string) => new Date(value).toLocaleString("vi-VN");

/**
 * Nhận định đã lưu có chứa doanh nghiệp `ticker`. Mở một bản dựng lại bảng từ số đã lưu,
 * không tính lại, nên người dùng đọc đúng con số mà nhận định đã dựa vào.
 */
export function SavedAnalyses({
  ticker,
  refresh,
}: {
  ticker: string;
  refresh: number;
}) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [opened, setOpened] = useState<Opened | null>(null);
  const [openingId, setOpeningId] = useState<number | null>(null);
  const [confirmingId, setConfirmingId] = useState<number | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [year, setYear] = useState<number | null>(null);
  const [error, setError] = useState("");
  const opening = useRef<AbortController | null>(null);

  useEffect(() => {
    const active = new AbortController();
    opening.current?.abort();
    setOpened(null);
    setConfirmingId(null);
    setError("");
    get<{ analyses: Entry[] }>(
      `/analyses?ticker=${encodeURIComponent(ticker)}`,
      active.signal,
    )
      .then((r) => {
        if (!active.signal.aborted) setEntries(r.analyses);
      })
      .catch((e: Error) => {
        if (!active.signal.aborted) setError(e.message);
      });
    return () => active.abort();
  }, [ticker, refresh]);

  async function open(entry: Entry) {
    opening.current?.abort();
    if (opened?.id === entry.id) {
      setOpened(null);
      return;
    }
    const active = new AbortController();
    opening.current = active;
    setOpeningId(entry.id);
    setError("");
    try {
      const value = await get<Opened>(`/analyses/${entry.id}`, active.signal);
      if (active.signal.aborted) return;
      setOpened(value);
      setYear(value.analysis.years.at(-1) ?? null);
    } catch (e) {
      if (!active.signal.aborted)
        setError(e instanceof Error ? e.message : "Không mở được nhận định");
    } finally {
      if (!active.signal.aborted) setOpeningId(null);
    }
  }

  async function deleteEntry(entry: Entry) {
    setDeleting(true);
    setError("");
    try {
      await remove(`/analyses/${entry.id}`, {
        expected_snapshot: entry.snapshot_id,
      });
      setEntries((list) => list.filter((e) => e.id !== entry.id));
      if (opened?.id === entry.id) setOpened(null);
      setConfirmingId(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Không xóa được nhận định");
    } finally {
      setDeleting(false);
    }
  }

  return (
    <section className="panel analysis-section saved-analyses">
      <h2>Nhận định đã lưu · {ticker}</h2>
      {error && <p role="alert">{error}</p>}
      {!entries.length && !error && (
        <p className="support-text">
          Chưa có nhận định nào chứa {ticker}. Viết nhận định ở khung trên rồi
          bấm “Lưu nhận định”.
        </p>
      )}
      <ul className="saved-analysis-list">
        {entries.map((entry) => (
          <li key={entry.id}>
            <div className="saved-analysis-head">
              <span>
                {entry.kind === "comparison" ? "So sánh" : "Phân tích"}{" "}
                <strong>{entry.tickers.join(" · ")}</strong>
                {entry.years.length === 2 &&
                  ` · ${entry.years[0]}–${entry.years[1]}`}
                {entry.mode === "preview" && " · xem thử"}
              </span>
              <span className="support-text">{when(entry.created_at)}</span>
            </div>
            <p className="saved-analysis-note">{entry.note}</p>
            <div className="saved-analysis-actions">
              <button
                className="button"
                aria-expanded={opened?.id === entry.id}
                disabled={openingId === entry.id}
                onClick={() => open(entry)}
              >
                {opened?.id === entry.id ? "Đóng" : "Mở số liệu đã lưu"}
              </button>
              <a
                className="button"
                href={apiUrl(`/analyses/${entry.id}?download=true`)}
              >
                Tải JSON
              </a>
              {confirmingId === entry.id ? (
                <>
                  <button
                    className="button danger"
                    disabled={deleting}
                    onClick={() => deleteEntry(entry)}
                  >
                    Xác nhận xóa
                  </button>
                  <button
                    className="button"
                    onClick={() => setConfirmingId(null)}
                  >
                    Hủy
                  </button>
                </>
              ) : (
                <button
                  className="button danger"
                  onClick={() => setConfirmingId(entry.id)}
                >
                  Xóa
                </button>
              )}
            </div>
            {opened?.id === entry.id && (
              <div className="saved-analysis-body">
                <p
                  role="status"
                  className={
                    opened.current.status === "unchanged"
                      ? "support-text"
                      : "notice"
                  }
                >
                  {currentText[opened.current.reason || opened.current.status]}
                </p>
                {opened.kind === "analysis" ? (
                  <YearTable
                    result={opened.analysis}
                    labels={resultLabels(opened.analysis)}
                  />
                ) : (
                  <ComparisonTable
                    result={opened.analysis}
                    labels={resultLabels(opened.analysis)}
                    year={year ?? opened.analysis.years.at(-1)!}
                    onYearChange={(value) => setYear(Number(value))}
                  />
                )}
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
