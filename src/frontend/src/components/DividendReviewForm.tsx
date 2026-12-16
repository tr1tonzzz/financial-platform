import { useEffect, useMemo, useState } from "react";
import { apiUrl, getAuthenticatedUsername, post } from "../api";
import { money } from "../formatting";
import { dividendReasons, shareDistributionLabels } from "../dividends";
import { DividendMetric } from "./DividendMetric";
import { StockDividendCell } from "./ShareDistributionDetails";
import { MarketEventSources } from "./MarketEventSources";
import {
  dividendReviewResolution,
  type Amendment,
  type AnnualPolicy,
  type DividendLedger,
  type ReviewPlan,
} from "../dividendReview";

export function DividendReviewForm({
  ledger,
  onChanged,
}: {
  ledger: DividendLedger;
  onChanged: () => void;
}) {
  const saved =
    ledger.review?.decision === "approved" ? ledger.review.resolution : {};
  const reviewer = getAuthenticatedUsername() ?? "";
  const [reason, setReason] = useState("");
  const [scope, setScope] = useState<"all" | "selected">("all");
  const [selected, setSelected] = useState(saved.notice_ids || []);
  const [policies, setPolicies] = useState<Record<string, AnnualPolicy>>(
    saved.annual_cash_policies || ledger.suggested_annual_cash_policies || {},
  );
  const [cashPlans, setCashPlans] = useState(saved.cash_plan_evidence || {});
  const [basisComplete, setBasisComplete] = useState(
    saved.basis_complete === true,
  );
  const [amendments, setAmendments] = useState<Record<string, Amendment>>(
    saved.amendments || {},
  );
  const [plan, setPlan] = useState(ledger.review_plan);
  const [planning, setPlanning] = useState(false);
  const [planReady, setPlanReady] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const proposal = useMemo(
    () => ({
      amendments: Object.fromEntries(
        Object.entries(amendments).filter(([, a]) => a.target_id && a.action),
      ),
    }),
    [amendments],
  );
  useEffect(() => {
    const controller = new AbortController();
    setPlanning(true);
    setPlanReady(false);
    const timer = window.setTimeout(() => {
      post<{ review_plan: ReviewPlan }>(
        `/dividend-collections/${ledger.id}/review-plan`,
        proposal,
        controller.signal,
      )
        .then((r) => {
          if (!controller.signal.aborted) {
            setPlan(r.review_plan);
            setPlanReady(true);
            setError("");
            setSelected((ids) =>
              ids.filter((id) => r.review_plan.notice_ids.includes(id)),
            );
          }
        })
        .catch((e) => {
          if (!controller.signal.aborted) setError(e.message);
        })
        .finally(() => {
          if (!controller.signal.aborted) setPlanning(false);
        });
    }, 250);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [ledger.id, proposal]);
  async function save(decision: "approved" | "rejected") {
    setSaving(true);
    setError("");
    try {
      await post(`/dividend-collections/${ledger.id}/reviews`, {
        expected_revision: ledger.review_revision,
        decision,
        reviewer,
        reason,
        review_scope: decision === "approved" ? scope : "selected",
        resolution:
          decision === "approved"
            ? {
                ...dividendReviewResolution(
                  plan,
                  scope,
                  selected,
                  policies,
                  basisComplete,
                  amendments,
                ),
                cash_plan_evidence: cashPlans,
              }
            : {},
      });
      onChanged();
    } catch (e) {
      setError(
        e instanceof Error ? e.message : "Không lưu được quyết định duyệt",
      );
    } finally {
      setSaving(false);
    }
  }
  function policy(year: number, next?: AnnualPolicy) {
    setPolicies((current) => {
      const copy = { ...current };
      if (next) copy[String(year)] = next;
      else delete copy[String(year)];
      return copy;
    });
  }
  const count = scope === "all" ? plan.notice_count : selected.length;
  return (
    <section className="panel analysis-section">
      <h2>Duyệt số liệu cổ tức · {ledger.payload.ticker}</h2>
      <p>
        Năm lợi nhuận {ledger.payload.start_year}–{ledger.payload.end_year};
        chứng từ đã thu đến {ledger.payload.as_of}. Các đợt chi trả có thể nằm ở
        năm sau năm lợi nhuận.
      </p>
      <p>
        Duyệt nội dung trích từ chứng từ. Xác nhận đủ năm và điều kiện tính tỷ
        số được xử lý riêng.
      </p>
      <MarketEventSources
        supplement={ledger.payload.market_event_supplement}
        collectionId={ledger.id}
      />
      {ledger.source_changes && (
        <p className="notice">
          So với lần #{ledger.source_changes.previous_collection_id} đã duyệt:{" "}
          {ledger.source_changes.unchanged_notice_ids.length} thông báo giữ
          nguyên nguồn và số trích;{" "}
          {ledger.source_changes.changed_notice_ids.length} thay đổi,{" "}
          {ledger.source_changes.added_notice_ids.length} mới,{" "}
          {ledger.source_changes.removed_notice_ids.length} không còn trong lần
          thu này; {ledger.source_changes.unreviewed_notice_ids.length} chưa
          được duyệt ở lần trước. Lần thu hiện tại vẫn cần quyết định duyệt
          riêng.
        </p>
      )}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <fieldset disabled={saving}>
        <legend>Các mục trong quyết định</legend>
        <label>
          Phạm vi duyệt
          <select
            value={scope}
            onChange={(e) => setScope(e.target.value as "all" | "selected")}
          >
            <option value="all">Tất cả số trích đủ điều kiện</option>
            <option value="selected">Chọn các thông báo đã đối chiếu</option>
          </select>
        </label>
        <p role="status">
          {planning
            ? "Đang kiểm tra các mục…"
            : `${count} thông báo sẽ được duyệt; ${plan.excluded.length} mục còn thiếu được giữ riêng.`}
        </p>
        <div className="analysis-table-scroll">
          <table className="analysis-table">
            <thead>
              <tr>
                <th>Năm lợi nhuận</th>
                <th>Các khoản đã trích</th>
                <th>Tổng mức đã thu (đồng/cổ phiếu)</th>
                <th>Cổ tức cổ phiếu (% từng đợt)</th>
                <th>Độ đầy đủ năm</th>
              </tr>
            </thead>
            <tbody>
              {ledger.review_summary.map((row) => (
                <tr key={row.year}>
                  <th>{row.year}</th>
                  <td>
                    {row.components.length
                      ? row.components.map((c, i) => (
                          <p key={`${c.notice_id}-${i}`}>
                            {scope === "selected" &&
                              plan.notice_ids.includes(c.notice_id) && (
                                <input
                                  type="checkbox"
                                  aria-label={`Duyệt thông báo ${c.notice_id}`}
                                  checked={selected.includes(c.notice_id)}
                                  onChange={(e) =>
                                    setSelected(
                                      e.target.checked
                                        ? [
                                            ...new Set([
                                              ...selected,
                                              c.notice_id,
                                            ]),
                                          ]
                                        : selected.filter(
                                            (v) => v !== c.notice_id,
                                          ),
                                    )
                                  }
                                />
                              )}
                            <a
                              href={apiUrl(
                                `/dividend-collections/${ledger.id}/sources/${c.source.sha256}`,
                              )}
                              target="_blank"
                              rel="noreferrer"
                            >
                              {c.notice_id}
                            </a>
                            {" · "}
                            {money(c.dps_vnd)} đồng/cổ phiếu · ĐKCC{" "}
                            {c.record_date || "chưa rõ"}
                          </p>
                        ))
                      : "Chưa thấy đợt tiền mặt; chưa kết luận bằng 0"}
                  </td>
                  <td>
                    {row.known_dps.value !== null
                      ? money(row.known_dps.value)
                      : dividendReasons[row.known_dps.reason || ""] ||
                        "Chưa đủ dữ liệu"}
                  </td>
                  <td>
                    <StockDividendCell
                      stock={row.stock_dividends}
                      collectionId={ledger.id}
                    />
                  </td>
                  <td>
                    {row.coverage_confirmed
                      ? "Có xác nhận tổng năm"
                      : "Chưa có xác nhận tổng năm"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!!ledger.share_distribution_events?.length && (
          <details>
            <summary>Đối chiếu số trích quyền cổ phiếu và phần lẻ</summary>
            {ledger.share_distribution_events.map((e) => (
              <div key={e.id}>
                <p>
                  {shareDistributionLabels[e.distribution_kind]} ·{" "}
                  {e.profit_year
                    ? `Năm lợi nhuận ${e.profit_year}`
                    : "Không gán năm lợi nhuận"}
                  :{" "}
                  <DividendMetric
                    cell={e.ratio_percent}
                    label="Tỷ lệ cổ phiếu"
                  />
                  {e.ratio_percent.value !== null && "%"} ·{" "}
                  <a
                    href={apiUrl(
                      `/dividend-collections/${ledger.id}/sources/${e.source.sha256}`,
                    )}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Đối chiếu thông báo {e.notice_id}
                  </a>
                </p>
                {e.ratio?.source_texts.map((text, i) => (
                  <p key={i}>{text}</p>
                ))}
                {e.rounding_terms.map((text, i) => (
                  <p key={i}>{text}</p>
                ))}
                {e.reasons.map((r) => (
                  <p key={r}>{dividendReasons[r] || r}</p>
                ))}
              </div>
            ))}
          </details>
        )}
        {scope === "selected" && (
          <div>
            {ledger.effective_notices
              .filter(
                (n) =>
                  plan.notice_ids.includes(n.notice_id) && !n.components.length,
              )
              .map((n) => (
                <label key={n.notice_id}>
                  <input
                    type="checkbox"
                    checked={selected.includes(n.notice_id)}
                    onChange={(e) =>
                      setSelected(
                        e.target.checked
                          ? [...new Set([...selected, n.notice_id])]
                          : selected.filter((i) => i !== n.notice_id),
                      )
                    }
                  />
                  {n.title}
                </label>
              ))}
          </div>
        )}
        {plan.excluded.length > 0 && (
          <div className="notice">
            <p>Các mục sau chưa được duyệt trong lô này:</p>
            <ul>
              {plan.excluded.map((n) => (
                <li key={n.notice_id}>
                  {n.title} ({n.notice_id}):{" "}
                  {n.reasons.map((r) => dividendReasons[r] || r).join("; ")}
                </li>
              ))}
            </ul>
          </div>
        )}
        {!!ledger.cash_plan_candidates?.length && (
          <section className="analysis-section">
            <h3>Kế hoạch cổ tức tiền mặt</h3>
            <p>
              Mở đúng trang chứng từ, đối chiếu mức DPS và chọn bằng chứng để
              xác nhận.
            </p>
            {ledger.review_summary.map(({ year }) => {
              const plans =
                ledger.cash_plan_candidates?.filter(
                  (item) => item.profit_year === year,
                ) || [];
              if (!plans.length) return null;
              const chosen = plans.find(
                (item) => item.evidence_id === cashPlans[String(year)],
              );
              return (
                <fieldset key={year}>
                  <legend>Năm lợi nhuận {year}</legend>
                  <label>
                    Bằng chứng kế hoạch DPS
                    <select
                      value={chosen?.evidence_id || ""}
                      onChange={(event) => {
                        const id = event.target.value;
                        setCashPlans((current) => {
                          const next = { ...current };
                          if (id) next[String(year)] = id;
                          else delete next[String(year)];
                          return next;
                        });
                      }}
                    >
                      <option value="">Chưa xác nhận kế hoạch</option>
                      {plans.map((item) => (
                        <option key={item.evidence_id} value={item.evidence_id}>
                          {money(item.planned_dps)} đồng/cp ·{" "}
                          {item.document_title} · trang {item.page}
                        </option>
                      ))}
                    </select>
                  </label>
                  {plans.map((item) => (
                    <p key={item.evidence_id}>
                      <a
                        target="_blank"
                        rel="noreferrer"
                        href={`${apiUrl(
                          `/dividend-collections/${ledger.id}/sources/${item.attachment_sha256}`,
                        )}#page=${item.page}`}
                      >
                        {item.document_title} · trang {item.page}
                      </a>
                      {" · "}
                      {item.published_date} · {item.excerpt}
                    </p>
                  ))}
                </fieldset>
              );
            })}
          </section>
        )}
        {((ledger.document_policy_candidates || []).length > 0 ||
          ledger.annual_total_candidates.length > 0) && (
          <section className="analysis-section">
            <h3>Chứng từ xác nhận tổng năm</h3>
            <p>
              Chứng từ chính sách được thu từ SSC; tổng năm ghi trong tin VSDC
              dùng để đối chiếu. Chỉ gợi ý chứng từ khi các số trích đồng ý về
              tổng năm. Kiểm tra trang và đoạn nguồn dưới đây; quyết định duyệt
              sẽ xác nhận những bằng chứng đang chọn. Có số khác nhau thì cần
              chọn sau khi đối chiếu, không tự lấy bản mới nhất.
            </p>
            {ledger.review_summary.map((row) => {
              const candidates = (
                ledger.document_policy_candidates || []
              ).filter((c) => c.profit_year === row.year);
              const official = ledger.annual_total_candidates.filter(
                (c) => c.profit_year === row.year,
              );
              if (!candidates.length && !official.length) return null;
              const current = policies[String(row.year)];
              const officialChosen = official.find(
                (c) => c.notice_id === current?.notice_id,
              );
              const officialNotice = ledger.effective_notices.find(
                (n) => n.notice_id === officialChosen?.notice_id,
              );
              const chosen = candidates.find(
                (c) => c.evidence_id === current?.evidence_id,
              );
              return (
                <fieldset key={row.year}>
                  <legend>Năm lợi nhuận {row.year}</legend>
                  <label>
                    Bằng chứng xác nhận tổng năm
                    <select
                      value={
                        current?.evidence_id ||
                        (current?.notice_id ? `vsdc:${current.notice_id}` : "")
                      }
                      onChange={(e) => {
                        const primary = official.find(
                          (c) => `vsdc:${c.notice_id}` === e.target.value,
                        );
                        if (primary) {
                          policy(row.year, {
                            decision: "cash_dividend_total",
                            notice_id: primary.notice_id,
                            total_dps_vnd: primary.total_dps_vnd,
                          });
                          return;
                        }
                        const fact = candidates.find(
                          (c) => c.evidence_id === e.target.value,
                        );
                        policy(
                          row.year,
                          fact
                            ? {
                                decision: fact.decision,
                                evidence_id: fact.evidence_id,
                              }
                            : undefined,
                        );
                      }}
                    >
                      <option value="">
                        Chưa xác nhận bằng chứng tổng năm
                      </option>
                      {official.map((fact) => (
                        <option
                          key={`vsdc:${fact.notice_id}`}
                          value={`vsdc:${fact.notice_id}`}
                        >
                          VSDC · {money(fact.total_dps_vnd)} đồng/cổ phiếu ·
                          Thông báo {fact.notice_id}
                        </option>
                      ))}
                      {candidates.map((fact) => (
                        <option key={fact.evidence_id} value={fact.evidence_id}>
                          SSC · {money(fact.total_dps_vnd)} đồng/cổ phiếu ·
                          Trang {fact.page} · {fact.document_title}
                        </option>
                      ))}
                    </select>
                  </label>
                  {officialChosen && (
                    <>
                      <p>{officialChosen.source_text}</p>
                      {officialNotice && (
                        <a
                          href={apiUrl(
                            `/dividend-collections/${ledger.id}/sources/${officialNotice.source.sha256}`,
                          )}
                          target="_blank"
                          rel="noreferrer"
                        >
                          Đối chiếu thông báo VSDC {officialChosen.notice_id}
                        </a>
                      )}
                    </>
                  )}
                  {chosen && (
                    <>
                      <p>{chosen.excerpt}</p>
                      <a
                        href={
                          apiUrl(
                            `/dividend-collections/${ledger.id}/sources/${chosen.source.sha256}`,
                          ) + `#page=${chosen.page}`
                        }
                        target="_blank"
                        rel="noreferrer"
                      >
                        Đối chiếu trang {chosen.page} ·{" "}
                        {chosen.method === "pdf_text"
                          ? "Đọc lớp chữ PDF"
                          : "Paddle và VietOCR"}
                      </a>
                    </>
                  )}
                </fieldset>
              );
            })}
          </section>
        )}
        <details>
          <summary>
            Đối chiếu tổng năm và phạm vi cổ phiếu — độc lập với duyệt số trích
          </summary>
          <p>
            Chọn chứng từ chỉ sau khi đã đọc nội dung. Không dùng tổng các đợt
            hoặc chữ “còn lại” để tự xác nhận đủ năm.
          </p>
          {ledger.review_summary.map((row) => {
            const current = policies[String(row.year)];
            const candidate = current?.notice_id
              ? `notice:${current.notice_id}`
              : current?.document_id
                ? `${current.document_id}:${current.attachment_sha256}`
                : "";
            return (
              <fieldset key={row.year}>
                <legend>Tổng cổ tức tiền mặt năm {row.year}</legend>
                <label>
                  Kết quả đối chiếu
                  <select
                    value={current?.decision || ""}
                    onChange={(e) =>
                      policy(
                        row.year,
                        e.target.value
                          ? {
                              decision: e.target
                                .value as AnnualPolicy["decision"],
                            }
                          : undefined,
                      )
                    }
                  >
                    <option value="">Chưa xác nhận tổng năm</option>
                    <option value="cash_dividend_total">
                      Chứng từ ghi rõ tổng cổ tức năm
                    </option>
                    <option value="no_cash_dividend">
                      Chứng từ xác nhận không chia tiền mặt
                    </option>
                  </select>
                </label>
                {current && !current.evidence_id && (
                  <>
                    <label>
                      Chứng từ đã thu
                      <select
                        value={candidate}
                        onChange={(e) => {
                          const [id, hash] = e.target.value.split(":");
                          if (id === "notice") {
                            const fact = ledger.annual_total_candidates.find(
                              (c) =>
                                c.profit_year === row.year &&
                                c.notice_id === hash,
                            );
                            if (fact)
                              policy(row.year, {
                                decision: "cash_dividend_total",
                                notice_id: hash,
                                total_dps_vnd: fact.total_dps_vnd,
                              });
                          } else
                            policy(row.year, {
                              decision: current.decision,
                              ...(id
                                ? { document_id: id, attachment_sha256: hash }
                                : {}),
                            });
                        }}
                      >
                        <option value="">Chọn chứng từ</option>
                        {current.decision === "cash_dividend_total" &&
                          ledger.annual_total_candidates
                            .filter((c) => c.profit_year === row.year)
                            .map((c) => (
                              <option
                                key={`notice:${c.notice_id}`}
                                value={`notice:${c.notice_id}`}
                              >
                                VSDC {c.notice_id} · tổng năm{" "}
                                {money(c.total_dps_vnd)} đồng/cổ phiếu
                              </option>
                            ))}
                        {ledger.policy_document_candidates.flatMap((d) =>
                          d.attachments.map((a) => (
                            <option
                              key={`${d.document_id}:${a.sha256}`}
                              value={`${d.document_id}:${a.sha256}`}
                            >
                              {d.title} · {a.filename}
                            </option>
                          )),
                        )}
                      </select>
                    </label>
                    {current.attachment_sha256 && (
                      <a
                        href={apiUrl(
                          `/dividend-collections/${ledger.id}/sources/${current.attachment_sha256}`,
                        )}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Đối chiếu PDF chính sách
                      </a>
                    )}
                    {current.decision === "cash_dividend_total" &&
                      !current.notice_id && (
                        <>
                          <label>
                            Tổng năm ghi trong chứng từ (đồng/cổ phiếu)
                            <input
                              inputMode="numeric"
                              value={current.total_dps_vnd || ""}
                              onChange={(e) =>
                                policy(row.year, {
                                  ...current,
                                  total_dps_vnd: e.target.value,
                                })
                              }
                            />
                          </label>
                          <label>
                            Trang PDF
                            <input
                              type="number"
                              min="1"
                              value={current.page || ""}
                              onChange={(e) =>
                                policy(row.year, {
                                  ...current,
                                  page: Number(e.target.value),
                                })
                              }
                            />
                          </label>
                          <label>
                            Đoạn ghi rõ tổng cổ tức và năm lợi nhuận
                            <textarea
                              value={current.excerpt || ""}
                              onChange={(e) =>
                                policy(row.year, {
                                  ...current,
                                  excerpt: e.target.value,
                                })
                              }
                            />
                          </label>
                          <p className="support-text">
                            Đây là xác nhận đối chiếu thủ công, không ghi thành
                            số máy trích hoặc thay đổi PDF.
                          </p>
                        </>
                      )}
                  </>
                )}
              </fieldset>
            );
          })}
          <label>
            <input
              type="checkbox"
              checked={basisComplete}
              onChange={(e) => setBasisComplete(e.target.checked)}
            />
            Đã đối chiếu phạm vi danh mục sự kiện cổ phiếu
          </label>
          <p>
            Xác nhận phạm vi không thay thế ngày GDKHQ hoặc thuyết minh EPS. Sự
            kiện còn thiếu chỉ chặn phép tính có liên quan.
          </p>
          {ledger.effective_notices
            .filter((n) => n.share_ratio)
            .map((n) => (
              <p key={n.notice_id}>
                {n.title}: ĐKCC {n.record_date || "chưa rõ"}; GDKHQ{" "}
                {n.ex_date || "chưa có nguồn"}; hạch toán{" "}
                {n.credit_date || "chưa ghép"}.
              </p>
            ))}
        </details>
        {ledger.payload.notices.some((n) => n.kind === "amendment") && (
          <details>
            <summary>Đối chiếu thông báo sửa/hủy</summary>
            {ledger.payload.notices
              .filter((n) => n.kind === "amendment")
              .map((n) => (
                <div key={n.notice_id}>
                  <p>{n.title}</p>
                  {ledger.review_suggestions?.[n.notice_id]?.before && (
                    <p>
                      Nội dung trước:{" "}
                      {ledger.review_suggestions[n.notice_id].before}
                      <br />
                      Nội dung sau:{" "}
                      {ledger.review_suggestions[n.notice_id].after}
                    </p>
                  )}
                  <label>
                    Thông báo gốc
                    <select
                      value={amendments[n.notice_id]?.target_id || ""}
                      onChange={(e) =>
                        setAmendments({
                          ...amendments,
                          [n.notice_id]: {
                            target_id: e.target.value,
                            action: amendments[n.notice_id]?.action || "",
                          },
                        })
                      }
                    >
                      <option value="">Chưa chọn</option>
                      {ledger.payload.notices
                        .filter((a) => a.notice_id !== n.notice_id)
                        .map((a) => (
                          <option key={a.notice_id} value={a.notice_id}>
                            {a.title}
                          </option>
                        ))}
                    </select>
                  </label>
                  <label>
                    Quan hệ đã đối chiếu
                    <select
                      value={amendments[n.notice_id]?.action || ""}
                      onChange={(e) => {
                        if (!e.target.value) {
                          const copy = { ...amendments };
                          delete copy[n.notice_id];
                          setAmendments(copy);
                        } else
                          setAmendments({
                            ...amendments,
                            [n.notice_id]: {
                              target_id:
                                amendments[n.notice_id]?.target_id || "",
                              action: e.target.value as Amendment["action"],
                            },
                          });
                      }}
                    >
                      <option value="">Chưa xác nhận</option>
                      <option value="metadata_only">
                        Chỉ sửa thông tin, không đổi quyền/số
                      </option>
                      <option value="cancel">
                        Hủy thông báo được tham chiếu
                      </option>
                    </select>
                  </label>
                </div>
              ))}
          </details>
        )}
        <label>
          Người duyệt
          <input value={reviewer} maxLength={120} readOnly />
        </label>
        <label>
          Lý do và bằng chứng đối chiếu
          <textarea
            value={reason}
            maxLength={2000}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
        <div className="analysis-actions">
          <button
            className="button primary"
            disabled={
              planning ||
              !planReady ||
              !reviewer.trim() ||
              !reason.trim() ||
              (!count &&
                !Object.keys(policies).length &&
                !Object.keys(cashPlans).length)
            }
            onClick={() => save("approved")}
          >
            {Object.keys(cashPlans).length
              ? `Lưu duyệt ${count} thông báo và ${Object.keys(cashPlans).length} kế hoạch`
              : `Duyệt ${count} thông báo đã đối chiếu`}
          </button>
          <button
            className="button"
            disabled={!reviewer.trim() || !reason.trim()}
            onClick={() => save("rejected")}
          >
            Từ chối bộ số trích
          </button>
        </div>
        <p className="support-text">
          Quyết định gắn với lần thu #{ledger.id}; không tự xác nhận đủ năm hoặc
          duyệt BCTC chứa EPS.
        </p>
      </fieldset>
    </section>
  );
}
