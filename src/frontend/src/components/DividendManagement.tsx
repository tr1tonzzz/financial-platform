import { useEffect, useState } from "react";
import { apiUrl, get, post } from "../api";
import { money } from "../formatting";
import type { DividendCollectionSummary } from "../documentCatalog";
import type { DividendLedger } from "../dividendReview";
import { dividendReasons } from "../dividends";
import { DividendNotices } from "./DividendNotices";
import { DividendDocuments } from "./DividendDocuments";
import { DividendReviewForm } from "./DividendReviewForm";
import { MarketEventSources } from "./MarketEventSources";

export function DividendManagement({
  view,
  collectionId,
  versions,
  onVersionSelected,
  onChanged,
  revision,
  onReviewRequested,
}: {
  view: "reports" | "review";
  collectionId: number;
  versions: DividendCollectionSummary[];
  onVersionSelected: (id: number) => void;
  onChanged?: () => void;
  revision: number;
  onReviewRequested: () => void;
}) {
  const [ledger, setLedger] = useState<DividendLedger | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [linking, setLinking] = useState(false);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setLedger(null);
    setError("");
    setLoading(Boolean(collectionId));
    if (collectionId)
      get<{ ledger: DividendLedger }>(
        `/dividend-collections/${collectionId}`,
        controller.signal,
      )
        .then((r) => {
          if (!controller.signal.aborted) setLedger(r.ledger);
        })
        .catch((e) => {
          if (!controller.signal.aborted) setError(e.message);
        })
        .finally(() => {
          if (!controller.signal.aborted) setLoading(false);
        });
    return () => controller.abort();
  }, [collectionId, revision, refresh]);
  const latestId = Math.max(...versions.map((v) => v.id), collectionId);
  return (
    <>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {loading && <p role="status">Đang tải số liệu cổ tức…</p>}
      {ledger && (
        <>
          {collectionId !== latestId && (
            <p role="status">
              Đang xem lần thu cũ. Quyết định duyệt chỉ gắn với lần #
              {collectionId}.
            </p>
          )}
          {versions.length > 1 && (
            <label>
              Lần thu
              <select
                aria-label="Lần thu cổ tức"
                value={collectionId}
                onChange={(e) => onVersionSelected(Number(e.target.value))}
              >
                {[...versions]
                  .sort((a, b) => b.id - a.id)
                  .map((v) => (
                    <option key={v.id} value={v.id}>
                      {new Date(v.created_at).toLocaleString("vi-VN")}
                      {v.id === latestId ? " · Hiện hành" : ""}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {ledger.payload.manual_documents?.length ? (
            <section>
              <h3>PDF do operator tải lên</h3>
              <p>
                Đối chiếu các trường với trang nguồn trước khi duyệt. Bộ PDF
                nhập tay chưa xác nhận độ phủ cả năm.
              </p>
              {ledger.payload.manual_documents.map((d) => (
                <details key={d.source.sha256}>
                  <summary>
                    {d.kind === "notice" ? "Thông báo" : "Nghị quyết"} ·{" "}
                    {d.source.filename}
                  </summary>
                  <p>
                    Ngày khai báo {d.published_date_declared} · Ngày đọc được{" "}
                    {d.document_date || "Chưa rõ"} · Số văn bản{" "}
                    {d.document_number || "Chưa rõ"}
                  </p>
                  {d.kind === "resolution" && (
                    <p>Cơ quan ban hành: {d.issuing_body || "Cần đối chiếu"}</p>
                  )}
                  {d.clauses?.map((clause, i) => (
                    <p key={i}>
                      <strong>
                        {clause.scope === "annual"
                          ? "Chính sách cả năm"
                          : clause.scope === "plan"
                            ? "Kế hoạch"
                            : "Khoản theo đợt"}{" "}
                        · Trang {clause.page}
                      </strong>{" "}
                      {clause.year}{" "}
                      {clause.amount && money(clause.amount) + " đồng/CP"}
                      <br />
                      {clause.excerpt}
                    </p>
                  ))}
                  {d.notice_fields && (
                    <p>
                      DPS {d.notice_fields.total_dps_vnd ?? "Chưa rõ"} đồng ·
                      Đăng ký cuối cùng{" "}
                      {d.notice_fields.record_date || "Chưa rõ"} · Dự kiến thanh
                      toán {d.notice_fields.scheduled_payment_date || "Chưa rõ"}
                    </p>
                  )}
                  {d.target_notice_id && (
                    <p>
                      Thông báo liên kết:{" "}
                      {ledger.payload.notices.find(
                        (n) => n.notice_id === d.target_notice_id,
                      )?.title || d.target_notice_id}
                    </p>
                  )}
                  {view === "review" &&
                    collectionId === latestId &&
                    d.kind === "notice" &&
                    !d.target_notice_id &&
                    ledger.payload.notices.some(
                      (n) =>
                        n.notice_id !== "pdf-" + d.source.sha256 &&
                        ["cash_dividend", "mixed"].includes(n.kind),
                    ) && (
                      <form
                        className="collection-fields"
                        onSubmit={async (e) => {
                          e.preventDefault();
                          if (linking) return;
                          const target = new FormData(e.currentTarget).get(
                            "target",
                          );
                          setLinking(true);
                          setError("");
                          try {
                            const result = await post<{
                              dividend_collection_id: number;
                            }>(
                              `/dividend-collections/${collectionId}/pdf-link`,
                              {
                                sha256: d.source.sha256,
                                target_notice_id: target,
                              },
                            );
                            onVersionSelected(result.dividend_collection_id);
                            onChanged?.();
                          } catch (err) {
                            setError((err as Error).message);
                          } finally {
                            setLinking(false);
                          }
                        }}
                      >
                        <label>
                          Gắn với đợt đã có
                          <select
                            name="target"
                            required
                            defaultValue=""
                            disabled={linking}
                          >
                            <option value="">Chọn thông báo gốc</option>
                            {ledger.payload.notices
                              .filter(
                                (n) =>
                                  n.notice_id !== "pdf-" + d.source.sha256 &&
                                  ["cash_dividend", "mixed"].includes(n.kind),
                              )
                              .map((n) => (
                                <option key={n.notice_id} value={n.notice_id}>
                                  {n.published_date} · {n.title}
                                </option>
                              ))}
                          </select>
                        </label>
                        <button className="button" disabled={linking}>
                          Lưu liên kết
                        </button>
                      </form>
                    )}
                  {d.pages.map((p) => (
                    <details key={p.page}>
                      <summary>
                        Trang {p.page} ·{" "}
                        {p.method === "pdf_text" ? "Lớp chữ PDF" : "OCR"}
                      </summary>
                      <a
                        href={
                          apiUrl(
                            `/dividend-collections/${collectionId}/sources/${d.source.sha256}`,
                          ) + `#page=${p.page}`
                        }
                        target="_blank"
                        rel="noreferrer"
                      >
                        Xem trang nguồn
                      </a>
                      <pre className="dividend-page-text">{p.text}</pre>
                    </details>
                  ))}
                </details>
              ))}
            </section>
          ) : null}
          {view === "review" ? (
            <DividendReviewForm
              key={`${ledger.id}:${ledger.review_revision}`}
              ledger={ledger}
              onChanged={() => {
                setRefresh((v) => v + 1);
                onChanged?.();
              }}
            />
          ) : (
            <section className="panel analysis-section">
              <h2>{ledger.payload.ticker} · Cổ tức theo năm lợi nhuận</h2>
              <p>
                Nguồn chốt đến {ledger.payload.as_of} · đã đọc{" "}
                {ledger.payload.pages_visited}/{ledger.payload.expected_pages}{" "}
                trang danh mục. Duyệt số trích và xác nhận tổng năm là hai trạng
                thái riêng.
              </p>
              <button className="button" onClick={onReviewRequested}>
                Đối chiếu và duyệt số trích
              </button>
              <div className="analysis-table-scroll">
                <table className="analysis-table">
                  <thead>
                    <tr>
                      <th>Năm lợi nhuận</th>
                      <th>Tổng mức đã thu (đồng/cổ phiếu)</th>
                      <th>Số trích</th>
                      <th>Tổng năm</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ledger.review_summary.map((row) => (
                      <tr key={row.year}>
                        <th>{row.year}</th>
                        <td>
                          {row.known_dps.value === null
                            ? dividendReasons[row.known_dps.reason || ""] ||
                              "Chưa đủ dữ liệu"
                            : money(row.known_dps.value)}
                        </td>
                        <td>
                          {row.source_review_status === "approved"
                            ? "Đã duyệt"
                            : row.source_review_status === "partially_reviewed"
                              ? "Đã duyệt một phần"
                              : row.source_review_status === "rejected"
                                ? "Đã từ chối"
                                : "Chờ duyệt"}
                        </td>
                        <td>
                          {row.coverage_confirmed
                            ? "Đã đối chiếu chứng từ tổng năm"
                            : "Chưa xác nhận đủ năm"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <h3>Thông báo cổ tức và quyền cổ phiếu</h3>
              <MarketEventSources
                supplement={ledger.payload.market_event_supplement}
                collectionId={ledger.id}
              />
              <p className="support-text">
                Các thông báo dưới đây thuộc cả giai đoạn{" "}
                {ledger.payload.start_year}–{ledger.payload.end_year}, chốt đến{" "}
                {ledger.payload.as_of}. Một đợt có thể có bản sửa hoặc thông báo
                hạch toán liên quan; không cộng mỗi tài liệu thành một đợt. BCTC
                được dùng chung từ kho báo cáo tài chính.
              </p>
              <DividendNotices
                notices={ledger.effective_notices.filter(
                  (n) => n.kind !== "shareholder_meeting",
                )}
                collectionId={ledger.id}
              />
              <DividendDocuments
                documents={ledger.payload.supplementary_disclosures}
                collectionId={ledger.id}
              />
            </section>
          )}
        </>
      )}
    </>
  );
}
