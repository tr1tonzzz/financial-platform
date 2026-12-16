import { useEffect, useRef, useState } from "react";
import { Upload, X } from "lucide-react";
import { get } from "../api";
import { useJob } from "../hooks/useJob";
import type { DividendLedger } from "../dividendReview";
import type { Job } from "../types";
import type { DocumentKind } from "../documentCatalog";

const sources = [
  {
    id: "ssc",
    title: "BCTC tự động",
    detail: "Bảng số liệu từ SSC",
  },
  {
    id: "pdf",
    title: "PDF báo cáo tài chính",
    detail: "Tải báo cáo hợp nhất",
  },
  {
    id: "dividend",
    title: "Cổ tức tự động",
    detail: "Thông báo VSDC và SSC",
  },
  {
    id: "dividend-pdf",
    title: "PDF quyền và cổ tức",
    detail: "Tải thông báo, nghị quyết",
  },
] as const;

export function PipelineControls({
  onFinished,
  onReviewDividend,
  onReviewReport,
}: {
  onFinished: (job: Job) => void;
  onReviewDividend: (collectionId: number) => void;
  onReviewReport: (runId: number) => void;
}) {
  const [source, setSource] = useState<(typeof sources)[number]["id"]>("ssc");
  const documentKind: DocumentKind =
    source === "dividend" || source === "dividend-pdf"
      ? "dividend"
      : "financial";
  const [dividendInput, setDividendInput] = useState("notice");
  const [published, setPublished] = useState("");
  const [targetId, setTargetId] = useState("");
  const [ledger, setLedger] = useState<DividendLedger | null>(null);
  const [ledgerError, setLedgerError] = useState("");
  const picker = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [fileError, setFileError] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [legalName, setLegalName] = useState("");
  const [ticker, setTicker] = useState("");
  const [year, setYear] = useState("");
  const [endYear, setEndYear] = useState("");
  const [options, setOptions] = useState<{
    kinds: Record<
      DocumentKind,
      { year_min: number; year_max: number; ticker_pattern: string }
    >;
  } | null>(null);
  const [optionsError, setOptionsError] = useState("");
  const {
    job,
    starting,
    busy,
    error,
    start: startJob,
  } = useJob("financial-job", (value) => {
    if (value.status === "completed") onFinished(value);
  });
  useEffect(() => {
    const controller = new AbortController();
    get<NonNullable<typeof options>>("/collection-options", controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setOptions(value);
      })
      .catch((e: Error) => {
        if (!controller.signal.aborted) setOptionsError(e.message);
      });
    return () => controller.abort();
  }, []);
  const dividend = documentKind === "dividend";
  const dividendPdf = source === "dividend-pdf";
  const manual = source === "pdf" || dividendPdf;
  useEffect(() => {
    setTargetId("");
    setLedger(null);
    setLedgerError("");
    if (!dividendPdf || dividendInput !== "notice" || !ticker) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      get<{ ledger: DividendLedger | null }>(
        `/dividends/${encodeURIComponent(ticker)}`,
        controller.signal,
      )
        .then((result) => {
          if (!controller.signal.aborted) setLedger(result.ledger);
        })
        .catch((err) => {
          if (!controller.signal.aborted) setLedgerError(err.message);
        });
    }, 250);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [dividendPdf, ticker, dividendInput]);

  function selectFile(files: FileList | null) {
    if (!files?.length || busy) return;
    const next = files[0];
    const message =
      files.length !== 1
        ? "Mỗi lượt chỉ xử lý một tệp PDF."
        : !/\.pdf$/i.test(next.name) && next.type !== "application/pdf"
          ? "Chọn tệp có định dạng PDF."
          : next.size === 0 || next.size > 50 * 1024 * 1024
            ? "Tệp phải có nội dung và tối đa 50 MiB."
            : "";
    setFileError(message);
    setFile(message ? null : next);
  }
  const constraints = options?.kinds[documentKind];
  const valid =
    constraints &&
    (!manual || (file && !fileError)) &&
    new RegExp(`^(?:${constraints.ticker_pattern})$`).test(ticker.trim()) &&
    /^\d{4}$/.test(year) &&
    Number(year) >= constraints.year_min &&
    Number(year) <= constraints.year_max &&
    (!dividend ||
      dividendPdf ||
      (/^\d{4}$/.test(endYear) &&
        Number(endYear) >= Number(year) &&
        Number(endYear) <= constraints.year_max));
  async function start() {
    if (!valid || busy) return;
    if (manual && file) {
      const query = new URLSearchParams({
        ticker: ticker.trim(),
        year,
        filename: file.name,
      });
      if (dividendPdf) {
        query.set("kind", dividendInput);
        query.set("published", published);
        if (dividendInput === "notice" && targetId)
          query.set("target_notice_id", targetId);
      } else if (legalName.trim()) query.set("legal_name", legalName.trim());
      await startJob(file, `/jobs/pdf?${query}`);
      return;
    }
    // Discovery quyết định nguồn theo phạm vi, không nhận URL tài liệu từ form.
    await startJob({
      action: dividend ? "collect-dividends" : "collect",
      ticker: ticker.trim(),
      year: Number(year),
      ...(dividend ? { end_year: Number(endYear) } : {}),
    });
  }

  return (
    <section className="panel pipeline-controls">
      <form
        className="collection-form"
        onSubmit={(e) => {
          e.preventDefault();
          void start();
        }}
      >
        <fieldset disabled={busy} className="collection-sources">
          <legend>Chọn nguồn thu thập</legend>
          <div
            className="collection-choices"
            role="tablist"
            aria-label="Nguồn thu thập"
          >
            {sources.map(({ id, title, detail }, index) => (
              <button
                key={id}
                type="button"
                id={`source-${id}`}
                role="tab"
                aria-selected={source === id}
                aria-controls="collection-inputs"
                tabIndex={source === id ? 0 : -1}
                className="collection-choice"
                onClick={() => {
                  if (source === id) return;
                  setSource(id);
                  setFile(null);
                  setFileError("");
                  setDragging(false);
                }}
                onKeyDown={(e) => {
                  const next = {
                    ArrowRight: (index + 1) % sources.length,
                    ArrowLeft: (index + sources.length - 1) % sources.length,
                    Home: 0,
                    End: sources.length - 1,
                  }[e.key];
                  if (next === undefined) return;
                  e.preventDefault();
                  const tab =
                    e.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>(
                      '[role="tab"]',
                    )[next];
                  tab?.focus();
                  tab?.click();
                }}
              >
                <span>
                  <strong>{title}</strong>
                  <small>{detail}</small>
                </span>
              </button>
            ))}
          </div>
        </fieldset>
        <div
          className="collection-body"
          role="tabpanel"
          id="collection-inputs"
          aria-labelledby={`source-${source}`}
        >
          {manual && (
            <div className="collection-upload">
              <h3>{dividendPdf ? "Chứng từ cổ tức" : "Tệp báo cáo"}</h3>
              {dividendPdf && (
                <label className="dividend-input-type">
                  Loại chứng từ
                  <select
                    disabled={busy}
                    value={dividendInput}
                    onChange={(e) => {
                      setDividendInput(e.target.value);
                      setFile(null);
                      setFileError("");
                      setPublished("");
                    }}
                  >
                    <option value="notice">Thông báo thực hiện quyền</option>
                    <option value="resolution">Nghị quyết cổ tức</option>
                  </select>
                </label>
              )}
              <p>
                {dividendPdf
                  ? dividendInput === "notice"
                    ? "Chọn thông báo trả cổ tức hoặc văn bản điều chỉnh."
                    : "Chọn nghị quyết ĐHĐCĐ hoặc HĐQT có điều khoản cổ tức."
                  : "BCTC hợp nhất năm đã kiểm toán, bằng tiếng Việt."}
              </p>
              <input
                hidden
                ref={picker}
                type="file"
                accept=".pdf,application/pdf"
                disabled={busy}
                onChange={(e) => {
                  selectFile(e.target.files);
                  e.target.value = "";
                }}
              />
              <div
                className={`collection-drop ${dragging ? "dragging" : ""}`}
                onDragOver={(e) => {
                  e.preventDefault();
                  if (!busy) setDragging(true);
                }}
                onDragLeave={(e) => {
                  if (!e.currentTarget.contains(e.relatedTarget as Node | null))
                    setDragging(false);
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragging(false);
                  selectFile(e.dataTransfer.files);
                }}
              >
                {file ? (
                  <>
                    <strong>{file.name}</strong>
                    <small>
                      {(file.size / 1024 / 1024).toLocaleString("vi-VN", {
                        maximumFractionDigits: 2,
                      })}{" "}
                      MiB
                    </small>
                    <div className="collection-file-actions">
                      <button
                        type="button"
                        className="button"
                        disabled={busy}
                        onClick={() => picker.current?.click()}
                      >
                        Đổi tệp
                      </button>
                      <button
                        type="button"
                        className="button"
                        disabled={busy}
                        aria-label="Bỏ tệp đã chọn"
                        onClick={() => setFile(null)}
                      >
                        <X size={16} />
                      </button>
                    </div>
                  </>
                ) : (
                  <button
                    className="collection-picker"
                    type="button"
                    disabled={busy}
                    onClick={() => picker.current?.click()}
                  >
                    <Upload size={27} aria-hidden="true" />
                    <strong>Kéo thả PDF vào đây</strong>
                    <small>Một tệp · Tối đa 50 MiB</small>
                    <span>Chọn tệp từ máy</span>
                  </button>
                )}
              </div>
              {fileError && (
                <p className="error" role="alert">
                  {fileError}
                </p>
              )}
            </div>
          )}
          <fieldset disabled={busy} className="collection-metadata">
            <legend>
              {dividend ? "Phạm vi thu thập" : "Thông tin báo cáo"}
            </legend>
            <div className="collection-fields">
              <label>
                Mã chứng khoán
                <input
                  required
                  maxLength={12}
                  value={ticker}
                  placeholder="VD. VNM"
                  pattern={constraints?.ticker_pattern}
                  onChange={(e) =>
                    setTicker(e.target.value.trim().toUpperCase())
                  }
                />
              </label>
              <label>
                {dividendPdf
                  ? "Năm lợi nhuận cần đối chiếu"
                  : dividend
                    ? "Từ năm lợi nhuận"
                    : "Năm tài chính"}
                <input
                  required
                  type="number"
                  value={year}
                  placeholder="VD. 2025"
                  min={constraints?.year_min}
                  max={constraints?.year_max}
                  onChange={(e) => setYear(e.target.value)}
                />
              </label>
              {dividend && !dividendPdf && (
                <label>
                  Đến năm lợi nhuận
                  <input
                    required
                    type="number"
                    value={endYear}
                    min={Number(year) || constraints?.year_min}
                    max={constraints?.year_max}
                    onChange={(e) => setEndYear(e.target.value)}
                  />
                </label>
              )}
            </div>
            {dividendPdf && (
              <div className="collection-fields">
                <label>
                  Ngày ký văn bản
                  <input
                    required
                    type="date"
                    value={published}
                    onChange={(e) => setPublished(e.target.value)}
                  />
                </label>
                {dividendInput === "notice" && (
                  <label>
                    Liên kết với thông báo
                    <select
                      value={targetId}
                      onChange={(e) => setTargetId(e.target.value)}
                    >
                      <option value="">Tạo bản ghi chờ duyệt</option>
                      {ledger?.payload.notices.map((n) => (
                        <option key={n.notice_id} value={n.notice_id}>
                          {n.published_date} · {n.title}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {ledgerError && <p role="alert">{ledgerError}</p>}
              </div>
            )}
            {manual && !dividendPdf && (
              <details className="collection-legal">
                <summary>Mã chưa đăng ký?</summary>
                <label>
                  Tên pháp lý của doanh nghiệp
                  <input
                    maxLength={250}
                    value={legalName}
                    onChange={(e) => setLegalName(e.target.value)}
                  />
                </label>
              </details>
            )}
          </fieldset>
        </div>
        <div className="collection-submit">
          <small>Kết quả được lưu để đối chiếu và duyệt.</small>
          <button
            className="button primary"
            disabled={busy || !options || (manual && !file)}
          >
            {starting
              ? "Đang gửi…"
              : manual
                ? "Xử lý PDF"
                : dividend
                  ? "Thu thập cổ tức"
                  : "Thu thập từ SSC"}{" "}
          </button>
        </div>
      </form>
      {!options && !optionsError && (
        <p role="status">Đang tải điều kiện thu thập…</p>
      )}
      {optionsError && (
        <p className="error" role="alert">
          Không tải được điều kiện thu thập: {optionsError}
        </p>
      )}
      {job && (
        <div className={`job-status ${job.status}`} role="status">
          <strong>
            {job.status === "running"
              ? "Đang chạy"
              : job.status === "completed"
                ? "Hoàn tất"
                : "Chưa hoàn tất"}{" "}
            · {job.ticker} ·{" "}
            {["collect-dividends", "import-dividend-pdf"].includes(job.action)
              ? "Quyền và cổ tức"
              : "BCTC"}{" "}
            · {job.year}
            {job.end_year ? `–${job.end_year}` : ""}
          </strong>
          <span>{job.message}</span>
          {job.status === "completed" && job.result?.dividend_collection_id && (
            <button
              type="button"
              className="button"
              onClick={() =>
                onReviewDividend(job.result!.dividend_collection_id!)
              }
            >
              Mở chứng từ để duyệt
            </button>
          )}
          {job.status === "completed" && job.result?.database_run_id && (
            <button
              type="button"
              className="button"
              onClick={() => onReviewReport(job.result!.database_run_id!)}
            >
              Mở bản #{job.result.database_run_id} để duyệt
            </button>
          )}
        </div>
      )}
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
    </section>
  );
}
