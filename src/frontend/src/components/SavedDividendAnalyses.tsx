import { useEffect, useRef, useState } from "react";
import { apiUrl, get, remove } from "../api";
import type { AnalysisValue } from "../analytics";
import { dividendReasons, type StockDividendYear } from "../dividends";
import { StockDividendCell } from "./ShareDistributionDetails";

type Entry = {
  id: number;
  created_at: string;
  note: string;
  snapshot_id: string;
};
type Saved = {
  analysis: {
    ticker: string;
    mode: string;
    snapshot_id: string;
    points: {
      year: number;
      run_id: number | null;
      calculations: Record<string, AnalysisValue>;
    }[];
    history: {
      collection?: { id: number } | null;
      years: {
        year: number;
        known_dps: AnalysisValue;
        stock_dividends?: StockDividendYear;
        annual_dps: AnalysisValue;
        reference_dps: AnalysisValue;
        payout_percent: AnalysisValue;
        payout_basis?: { status: string };
      }[];
    };
  };
  user_note: string;
  compatibility?: { requires_recalculation: boolean; reason: string | null };
};
export function SavedDividendAnalyses({
  ticker,
  refresh,
  onDeleted,
}: {
  ticker: string;
  refresh: number;
  onDeleted?: (id: number) => void;
}) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [saved, setSaved] = useState<Saved | null>(null);
  const [error, setError] = useState("");
  const [openedId, setOpenedId] = useState<number | null>(null);
  const [opening, setOpening] = useState(false);
  const [confirmingId, setConfirmingId] = useState<number | null>(null);
  const [deleting, setDeleting] = useState(false);
  const openingRequest = useRef<AbortController | null>(null);
  const context = useRef(0);
  function close() {
    openingRequest.current?.abort();
    setOpenedId(null);
    setSaved(null);
    setOpening(false);
  }
  useEffect(() => {
    const active = new AbortController();
    ++context.current;
    close();
    setConfirmingId(null);
    setDeleting(false);
    setEntries([]);
    setError("");
    if (ticker)
      get<{ analyses: Entry[] }>(
        `/dividend-analyses?ticker=${encodeURIComponent(ticker)}`,
        active.signal,
      )
        .then((r) => {
          if (!active.signal.aborted) setEntries(r.analyses);
        })
        .catch((e) => {
          if (!active.signal.aborted) setError(e.message);
        });
    return () => {
      active.abort();
      openingRequest.current?.abort();
      ++context.current;
    };
  }, [ticker, refresh]);
  async function open(id: number) {
    if (id === openedId) {
      close();
      return;
    }
    close();
    const active = new AbortController();
    openingRequest.current = active;
    setOpenedId(id);
    setOpening(true);
    setError("");
    try {
      const value = await get<Saved>(`/dividend-analyses/${id}`, active.signal);
      if (!active.signal.aborted) setSaved(value);
    } catch (e) {
      if (!active.signal.aborted) {
        setError(
          e instanceof Error ? e.message : "Không đọc được lần phân tích",
        );
        setOpenedId(null);
      }
    } finally {
      if (!active.signal.aborted) setOpening(false);
    }
  }
  async function deleteEntry(entry: Entry) {
    if (deleting) return;
    const activeContext = context.current;
    setDeleting(true);
    setError("");
    try {
      await remove(`/dividend-analyses/${entry.id}`, {
        expected_snapshot: entry.snapshot_id,
      });
      if (activeContext !== context.current) return;
      if (openedId === entry.id) close();
      setEntries((previous) => previous.filter((e) => e.id !== entry.id));
      setConfirmingId(null);
      onDeleted?.(entry.id);
    } catch (e) {
      if (activeContext === context.current)
        setError(
          e instanceof Error ? e.message : "Không xóa được lần phân tích",
        );
    } finally {
      if (activeContext === context.current) setDeleting(false);
    }
  }
  const display = (v: AnalysisValue) =>
    v.value === null
      ? dividendReasons[v.reason || ""] || "Chưa đủ dữ liệu"
      : v.value;
  if (!ticker) return null;
  return (
    <section className="panel analysis-section">
      <h2>Các lần phân tích đã lưu</h2>
      {error && <p role="alert">{error}</p>}
      {!entries.length && (
        <p>Chưa có lần phân tích được lưu trên máy chủ cho doanh nghiệp này.</p>
      )}
      {entries.map((e) => (
        <div key={e.id}>
          <p>
            <button
              className="button"
              disabled={deleting}
              aria-expanded={openedId === e.id}
              onClick={() => open(e.id)}
            >
              {openedId === e.id ? "Đóng" : "Mở"} lần #{e.id} ·{" "}
              {new Date(e.created_at).toLocaleString("vi-VN")}
            </button>{" "}
            <a
              className="button"
              href={apiUrl(`/dividend-analyses/${e.id}?download=true`)}
            >
              Tải JSON đã lưu
            </a>{" "}
            <a
              className="button"
              href={apiUrl(`/dividend-analyses/${e.id}?bundle=true`)}
            >
              Tải gói đối chiếu ZIP
            </a>{" "}
            <button
              className="button danger"
              disabled={deleting}
              onClick={() => {
                setConfirmingId(e.id);
                setError("");
              }}
            >
              Xóa lần #{e.id}
            </button>
          </p>
          {confirmingId === e.id && (
            <div
              role="group"
              aria-label={`Xác nhận xóa lần phân tích #${e.id}`}
            >
              <p>
                Xóa lần phân tích #{e.id} và ghi chú đã lưu? Không thể hoàn tác.
                Báo cáo, nguồn và quyết định duyệt được giữ nguyên.
              </p>
              <div className="analysis-actions">
                <button
                  className="button"
                  disabled={deleting}
                  onClick={() => setConfirmingId(null)}
                >
                  Hủy xóa
                </button>
                <button
                  className="button danger"
                  disabled={deleting}
                  onClick={() => deleteEntry(e)}
                >
                  {deleting ? "Đang xóa…" : `Xác nhận xóa lần #${e.id}`}
                </button>
              </div>
            </div>
          )}
        </div>
      ))}
      {opening && <p role="status">Đang mở lần phân tích…</p>}
      {saved && (
        <div>
          <h3>
            {saved.analysis.ticker} ·{" "}
            {saved.analysis.mode === "preview"
              ? "Bản xem thử đã lưu"
              : "Bản dùng đầu vào đã duyệt"}
          </h3>
          <p>{saved.user_note || "Không có ghi chú."}</p>
          <p className="support-text">
            Bản lưu giữ số và quyết định tại lúc tính; dữ liệu được duyệt sau đó
            không sửa lại bản này.
          </p>
          {saved.compatibility?.requires_recalculation && (
            <p role="status" className="notice">
              {dividendReasons[saved.compatibility.reason || ""] ||
                "Bản lưu cần được tính lại bằng luồng phân tích hiện hành."}
            </p>
          )}
          {saved.analysis.points.map((p) => (
            <details key={p.year} open>
              <summary>
                {p.year} · Bản dữ liệu #{p.run_id || "thiếu"}
              </summary>
              {Object.entries(p.calculations).map(([key, v]) => (
                <p key={key}>
                  {v.label}: {display(v)}{" "}
                  {v.value !== null ? (v.unit === "VND" ? "đồng" : "lần") : ""}
                </p>
              ))}
            </details>
          ))}
          {saved.analysis.history.years.map((y) => (
            <div key={y.year}>
              <p>
                Lợi nhuận {y.year}: DPS các đợt đã thu {display(y.known_dps)};
                DPS năm {display(y.annual_dps)}; DPS tham chiếu{" "}
                {display(y.reference_dps)};{" "}
                {y.payout_percent.label || "tỷ lệ cổ tức / EPS"}{" "}
                {display(y.payout_percent)}.
                {y.payout_percent.calculation_scope ===
                  "announced_installments" &&
                  " Tỷ lệ theo các đợt đã công bố thuộc dữ liệu lúc lưu, chưa xác nhận tổng cuối cùng cả năm."}
              </p>
              {y.stock_dividends && saved.analysis.history.collection && (
                <div>
                  Cổ tức cổ phiếu:
                  <StockDividendCell
                    stock={y.stock_dividends}
                    collectionId={saved.analysis.history.collection.id}
                  />
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
