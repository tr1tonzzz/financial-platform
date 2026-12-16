import { useEffect, useRef, useState } from "react";
import { Download } from "lucide-react";
import { apiUrl, get, post } from "../api";
import { sourceName } from "../formatting";
import {
  periodKey,
  reportCompanies,
  reportPeriods,
  selectDividendCollection,
  selectedReport,
  dividendAvailableYears,
  isSscReport,
} from "../reportSelection";
import type { ReportSummary } from "../types";
import type { DividendCollectionSummary } from "../documentCatalog";
import { DividendHistory } from "./DividendHistory";
import { DividendYieldPanel } from "./DividendYieldPanel";
import { SavedDividendAnalyses } from "./SavedDividendAnalyses";
import { type DividendResult } from "../dividends";
import { YearRangeSelect } from "./YearRangeSelect";
import {
  DividendCashFlow,
  DividendEvidence,
} from "./DividendFinancialAnalysis";

export function DividendWorkspace({
  reports,
  loading,
  error,
  onOpen,
  dataRevision,
  onManage,
  routeCompany,
  onCompanyChange,
}: {
  onManage: () => void;
  dataRevision: number;
  reports: ReportSummary[];
  loading: boolean;
  error: string;
  onOpen: (run: number) => void;
  routeCompany?: string;
  onCompanyChange?: (company: string) => void;
}) {
  const [ticker, setTicker] = useState(routeCompany || "");
  useEffect(() => {
    if (routeCompany !== undefined) setTicker(routeCompany);
  }, [routeCompany]);
  const [collections, setCollections] = useState<DividendCollectionSummary[]>(
    [],
  );
  const [collectionsLoading, setCollectionsLoading] = useState(true);
  const [collectionsError, setCollectionsError] = useState("");
  const [collectionVersions, setCollectionVersions] = useState<
    Record<string, number>
  >({});
  useEffect(() => {
    const active = new AbortController();
    setCollectionsLoading(true);
    setCollectionsError("");
    get<{ collections: DividendCollectionSummary[] }>(
      "/dividend-collections",
      active.signal,
    )
      .then((r) => {
        if (!active.signal.aborted) setCollections(r.collections);
      })
      .catch((e: Error) => {
        if (!active.signal.aborted) setCollectionsError(e.message);
      })
      .finally(() => {
        if (!active.signal.aborted) setCollectionsLoading(false);
      });
    return () => active.abort();
  }, [dataRevision]);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [versions, setVersions] = useState<Record<string, number>>({});
  const [mode, setMode] = useState<"approved" | "preview">("approved");
  const [referenceDate, setReferenceDate] = useState("");
  const [referencePrice, setReferencePrice] = useState("");
  const [data, setData] = useState<DividendResult | null>(null);
  const [failure, setFailure] = useState("");
  const [running, setRunning] = useState(false);
  const [note, setNote] = useState("");
  const [noteSnapshot, setNoteSnapshot] = useState<string | null>(null);
  const [savedId, setSavedId] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [savedRefresh, setSavedRefresh] = useState(0);
  const displayedSnapshot = useRef<string | null>(null);
  displayedSnapshot.current = data?.snapshot_id ?? null;
  const [view, setView] = useState<"history" | "cash">("history");
  // Luồng chính chỉ đọc bảng SSC; các bản PDF cũ còn trong kho nguồn để đối chiếu.
  const sourceReports = reports.filter(isSscReport);
  const companyNames = new Map(
    reportCompanies(sourceReports).map((c) => [c.ticker, c.name]),
  );
  collections.forEach((c) => {
    if (!companyNames.has(c.ticker)) companyNames.set(c.ticker, c.ticker);
  });
  const companies = [...companyNames]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([ticker, name]) => ({ ticker, name }));
  const ledgerVersions = collections
    .filter((c) => c.ticker === ticker)
    .sort((a, b) => b.id - a.id);
  const availableYears = [
    ...new Set([
      ...dividendAvailableYears(sourceReports, ticker),
      ...ledgerVersions.flatMap((c) => dividendAvailableYears([], ticker, c)),
    ]),
  ].sort((a, b) => a - b);
  const requestedYears = availableYears.filter(
    (y) => (!start || y >= Number(start)) && (!end || y <= Number(end)),
  );
  const collection = selectDividendCollection(
    collections,
    ticker,
    mode,
    collectionVersions,
    requestedYears,
  );
  const collectionId = collection?.id;
  const availableYearKey = availableYears.join(",");
  useEffect(() => {
    // Đổi bộ nguồn có thể làm mất năm đang chọn; trở về toàn bộ giai đoạn
    // thay vì để dropdown hiển thị khác với khoảng gửi lên API.
    const currentYears = availableYearKey.split(",");
    if (
      (start && !currentYears.includes(start)) ||
      (end && !currentYears.includes(end))
    ) {
      setStart("");
      setEnd("");
    }
  }, [availableYearKey, start, end]);
  const effectiveStart =
    start || (availableYears.length ? String(Math.min(...availableYears)) : "");
  const effectiveEnd =
    end || (availableYears.length ? String(Math.max(...availableYears)) : "");
  const periods = reportPeriods(
    sourceReports,
    [ticker],
    effectiveStart,
    effectiveEnd,
  );
  // Dùng đúng một bản đang hiển thị mỗi năm; lựa chọn mặc định không thay cổng duyệt dòng 21/36.
  const ids = periods
    .map((p) => selectedReport(p, versions))
    .filter((id) => id > 0);
  const validPeriod =
    ((!start && !end) || Boolean(start && end)) &&
    (!start || availableYears.includes(Number(start))) &&
    (!end || availableYears.includes(Number(end))) &&
    Number(effectiveStart) <= Number(effectiveEnd);
  const sourcePolicy = "ssc_only";
  const serializedRequest = JSON.stringify({
    kind: "dividend",
    mode,
    source_policy: sourcePolicy,
    ...(referenceDate ? { reference_date: referenceDate } : {}),
    ...(referencePrice ? { reference_price_vnd: referencePrice } : {}),
    run_ids: ids,
    ...(collectionId ? { dividend_collection_id: collectionId } : {}),
    ...(effectiveStart && effectiveEnd
      ? { start_year: Number(effectiveStart), end_year: Number(effectiveEnd) }
      : {}),
  });
  const automaticRequest =
    !loading &&
    !collectionsLoading &&
    !collectionsError &&
    !error &&
    ticker &&
    (ids.length || collectionId) &&
    validPeriod
      ? serializedRequest
      : null;
  useEffect(() => {
    setData(null);
    setFailure("");
    setSavedId(null);
    setRunning(Boolean(automaticRequest));
    if (!automaticRequest) return;
    const active = new AbortController();
    // Hủy khi đổi lựa chọn hoặc dữ liệu nguồn thay đổi để phản hồi cũ không hiện trong bối cảnh mới.
    post<DividendResult>(
      "/analytics",
      JSON.parse(automaticRequest),
      active.signal,
    )
      .then((result) => {
        if (!active.signal.aborted) setData(result);
      })
      .catch((e: Error) => {
        if (!active.signal.aborted) setFailure(e.message);
      })
      .finally(() => {
        if (!active.signal.aborted) setRunning(false);
      });
    return () => active.abort();
  }, [automaticRequest, reports, dataRevision]);
  const staleNote = Boolean(note && noteSnapshot !== data?.snapshot_id);
  async function save() {
    if (!data || staleNote || saving) return;
    setSaving(true);
    setFailure("");
    try {
      const stored = await post<{ id: number }>("/dividend-analyses", {
        selection: {
          kind: "dividend",
          mode,
          source_policy: sourcePolicy,
          run_ids: ids,
          ...(data.history.collection
            ? { dividend_collection_id: data.history.collection.id }
            : {}),
          start_year: data.years[0],
          end_year: data.years[data.years.length - 1],
          ...(referenceDate ? { reference_date: referenceDate } : {}),
          ...(referencePrice ? { reference_price_vnd: referencePrice } : {}),
        },
        expected_snapshot: data.snapshot_id,
        note,
      });
      if (displayedSnapshot.current !== data.snapshot_id) return;
      setSavedId(stored.id);
      setSavedRefresh((r) => r + 1);
    } catch (e) {
      if (displayedSnapshot.current === data.snapshot_id)
        setFailure(e instanceof Error ? e.message : "Không lưu được phân tích");
    } finally {
      setSaving(false);
    }
  }
  return (
    <div className="content analytics-workspace dividend-workspace">
      <div className="page-heading">
        <div>
          <h1>Phân tích cổ tức</h1>
          <p>Lịch sử chi trả, DPS và khả năng chi trả từ dòng tiền.</p>
        </div>
      </div>
      <section className="panel analysis-section">
        <h2>Chọn doanh nghiệp và giai đoạn</h2>
        {(error || loading || collectionsError || collectionsLoading) && (
          <p role="status">
            {error || collectionsError || "Đang tải danh mục…"}
          </p>
        )}
        <div className="analysis-actions">
          <label>
            Doanh nghiệp
            <select
              aria-label="Doanh nghiệp phân tích cổ tức"
              value={ticker}
              onChange={(e) => {
                setTicker(e.target.value);
                onCompanyChange?.(e.target.value);
                // Giá là của một mã; đổi doanh nghiệp thì bỏ giá cũ.
                setReferencePrice("");
                setStart("");
                setEnd("");
              }}
            >
              <option value="">Chọn doanh nghiệp</option>
              {companies.map((c) => (
                <option key={c.ticker} value={c.ticker}>
                  {c.ticker} · {c.name}
                </option>
              ))}
            </select>
          </label>
          <YearRangeSelect
            years={availableYears}
            start={start}
            end={end}
            labelPrefix="Cổ tức"
            disabled={!ticker || loading || collectionsLoading}
            onChange={(from, to) => {
              setStart(from);
              setEnd(to);
            }}
          />
          <label>
            Cơ sở dữ liệu
            <select
              aria-label="Cơ sở phân tích cổ tức"
              value={mode}
              onChange={(e) =>
                setMode(e.target.value as "approved" | "preview")
              }
            >
              <option value="approved">Chỉ số liệu đã duyệt</option>
              <option value="preview">Xem thử số liệu chưa duyệt</option>
            </select>
          </label>
        </div>
        {collection && (
          <p className="support-text">
            Nguồn cổ tức VSDC #{collection.id} · {collection.start_year}–
            {collection.end_year} ·{" "}
            {collection.review_status === "approved"
              ? "Đã duyệt"
              : collection.review_status === "rejected"
                ? "Đã từ chối"
                : "Chờ duyệt"}
            .
            {collection.id !== ledgerVersions[0]?.id &&
              " Có lần thu mới hơn trong danh sách lựa chọn."}
          </p>
        )}
        <details>
          <summary>Chọn bản báo cáo sử dụng</summary>
          <p className="support-text">
            Kết quả tự cập nhật theo lựa chọn. Số tài chính từ bảng SSC, sự kiện
            cổ tức từ VSDC, chứng từ chính sách từ SSC RDP. Ngày giao dịch không
            hưởng quyền cần nguồn chính thức nêu rõ. PDF đính kèm dùng để đối
            chiếu thủ công; mỗi số giữ nguồn và trạng thái duyệt.
          </p>
          <label>
            Ngày cơ sở cổ phiếu tham chiếu (tùy chọn)
            <input
              type="date"
              value={referenceDate}
              onChange={(e) => setReferenceDate(e.target.value)}
            />
          </label>
          <p className="support-text">
            Để trống: dùng cơ sở của đợt quyền tiền mặt cuối đang xem. Nhập ngày
            riêng sẽ yêu cầu đối chiếu cơ sở cổ phiếu tại ngày đó.
          </p>
          <p className="support-text">
            Dùng đúng bản SSC đang chọn; chế độ đã duyệt chỉ dùng đầu vào đã
            duyệt. Ô thiếu hoặc bằng 0 được giữ nguyên để kiểm tra. Mở dữ liệu
            nguồn để đối chiếu PDF và ghi quyết định duyệt; hệ thống không tự
            lấy số OCR thay cho bảng SSC.
          </p>
          {ledgerVersions.length > 0 && (
            <label>
              Lần thu nguồn cổ tức
              <select
                aria-label="Lần thu nguồn cổ tức"
                value={collectionId}
                onChange={(e) =>
                  setCollectionVersions({
                    ...collectionVersions,
                    [ticker]: Number(e.target.value),
                  })
                }
              >
                {ledgerVersions.map((c) => (
                  <option key={c.id} value={c.id}>
                    #{c.id} · {c.start_year}–{c.end_year} ·{" "}
                    {new Date(c.created_at).toLocaleString("vi-VN")} ·{" "}
                    {c.review_status === "approved"
                      ? "Đã duyệt"
                      : c.review_status === "rejected"
                        ? "Đã từ chối"
                        : "Chờ duyệt"}
                  </option>
                ))}
              </select>
            </label>
          )}
          <p className="support-text">
            Khoảng đang xem: {effectiveStart || "—"}–{effectiveEnd || "—"}.
            Thiếu BCTC không làm mất lịch sử cổ tức VSDC của năm đó.
          </p>
          <div className="analysis-version-grid">
            {periods.map((p) => (
              <label key={periodKey(p)}>
                {p.ticker} · {p.year}
                <select
                  aria-label={`Bản cổ tức ${p.year}`}
                  value={versions[periodKey(p)] ?? ""}
                  onChange={(e) => {
                    const next = { ...versions };
                    if (e.target.value === "") delete next[periodKey(p)];
                    else next[periodKey(p)] = Number(e.target.value);
                    setVersions(next);
                  }}
                >
                  <option value="">
                    Tự động · Bản #{selectedReport(p, {})}
                  </option>
                  <option value={0}>Không sử dụng năm này</option>
                  {Boolean(versions[periodKey(p)]) &&
                    !p.options.some(
                      (r) => r.run_id === versions[periodKey(p)],
                    ) && (
                      <option value={versions[periodKey(p)]} disabled>
                        Bản #{versions[periodKey(p)]} không còn trong nguồn đang
                        chọn · cần chọn lại
                      </option>
                    )}
                  {p.options.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {sourceName(r.pipeline)} · Bản #{r.run_id} ·{" "}
                      {r.dataset_approved
                        ? "Đã duyệt bộ bảng"
                        : "Chưa duyệt bộ bảng"}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </div>
        </details>
        {ticker && !validPeriod && (
          <p role="alert">Chọn đủ hai mốc năm theo đúng thứ tự.</p>
        )}
        {ticker && !collectionsLoading && !ids.length && !collectionId && (
          <p>
            Chưa chọn nguồn để phân tích. Chọn ít nhất một BCTC hoặc thu bộ
            nguồn cổ tức trong Quản lý dữ liệu.
          </p>
        )}
        {!loading && !companies.length && (
          <p>Chưa có báo cáo tài chính hoặc bộ nguồn cổ tức để phân tích.</p>
        )}
        {running && <p role="status">Đang cập nhật phân tích cổ tức…</p>}

        {failure && <p role="alert">{failure}</p>}
      </section>
      {data && (
        <>
          <p
            role="status"
            className={
              data.mode === "preview" ? "analysis-preview" : "analysis-approved"
            }
          >
            {data.mode === "preview"
              ? "XEM THỬ · Số chưa duyệt; chưa là kết quả đã xác nhận."
              : "Chỉ sử dụng đầu vào đã duyệt; số chưa đủ điều kiện có lý do riêng."}
          </p>
          <div
            className="function-tabs"
            role="tablist"
            aria-label="Nội dung phân tích cổ tức"
          >
            {(
              [
                ["history", "Lịch sử cổ tức"],
                ["cash", "Lợi nhuận & dòng tiền"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                role="tab"
                aria-selected={view === key}
                onClick={() => setView(key)}
              >
                {label}
              </button>
            ))}
          </div>
          {view === "history" && (
            <DividendYieldPanel
              result={data.dividend_yield}
              price={referencePrice}
              onApply={setReferencePrice}
              disabled={running}
            />
          )}
          {view === "history" && (
            <DividendHistory
              history={data.history}
              onOpen={onOpen}
              preview={data.mode === "preview"}
            />
          )}
          {view === "cash" && <DividendCashFlow data={data} onOpen={onOpen} />}
          <DividendEvidence data={data} onOpen={onOpen} onManage={onManage} />
          <section className="panel analysis-section">
            <h2>Ghi chú và lưu phân tích</h2>
            {staleNote && (
              <div className="analysis-note-context" role="status">
                <p>
                  Ghi chú được giữ từ kết quả trước. Kiểm tra lại nội dung khi
                  đổi doanh nghiệp, giai đoạn hoặc dữ liệu trước khi lưu cùng
                  kết quả này.
                </p>
                <button
                  className="button"
                  onClick={() => setNoteSnapshot(data.snapshot_id)}
                  disabled={saving}
                >
                  Dùng ghi chú cho kết quả này
                </button>
              </div>
            )}
            <label>
              Ghi chú
              <textarea
                aria-label="Ghi chú cổ tức"
                value={note}
                maxLength={5000}
                disabled={saving}
                onChange={(e) => {
                  setNote(e.target.value);
                  setNoteSnapshot(e.target.value ? data.snapshot_id : null);
                  setSavedId(null);
                }}
              />
            </label>
            <button
              className="button"
              onClick={save}
              disabled={saving || staleNote}
            >
              <Download size={15} />
              Lưu lần phân tích và ghi chú
            </button>
            <p className="support-text">
              Giữ số đầu vào, trạng thái duyệt, công thức, nguồn và phần còn
              thiếu trên PostgreSQL; có thể mở lại đúng bản đã lưu.
            </p>
            {savedId && (
              <a
                className="button"
                href={apiUrl(`/dividend-analyses/${savedId}?download=true`)}
              >
                Tải JSON đã lưu #{savedId}
              </a>
            )}
          </section>
        </>
      )}
      {ticker && (
        <SavedDividendAnalyses
          ticker={ticker}
          refresh={savedRefresh}
          onDeleted={(id) =>
            setSavedId((current) => (current === id ? null : current))
          }
        />
      )}
    </div>
  );
}
