import { apiUrl } from "../api";
import { money } from "../formatting";
import {
  dividendReasons,
  dividendValue as value,
  type DividendHistoryResult,
} from "../dividends";
import { DividendNotices } from "./DividendNotices";
import { MarketEventSources } from "./MarketEventSources";
import { FinancialChart } from "./FinancialChart";
import { FinancialDerivations } from "./FinancialDerivations";
import { DividendMetric } from "./DividendMetric";
import { DividendPaymentTimeline } from "./DividendPaymentTimeline";
import {
  ShareDistributionDetails,
  StockDividendCell,
} from "./ShareDistributionDetails";

export function DividendHistory({
  history,
  preview = false,
  onOpen,
}: {
  history: DividendHistoryResult;
  preview?: boolean;
  onOpen?: (run: number) => void;
}) {
  if (!history.collection)
    return <p>Chưa có bộ nguồn cổ tức của doanh nghiệp đang chọn.</p>;
  const years = history.years;
  return (
    <>
      <section className="panel analysis-section">
        <h2>Cổ tức theo năm lợi nhuận</h2>
        <MarketEventSources
          supplement={history.market_event_supplement}
          collectionId={history.collection.id}
        />
        <p>
          Tổng hợp theo năm lợi nhuận. “Payout cả năm” dùng tổng năm đã xác
          nhận; “DPS các đợt / EPS” chỉ dùng các khoản đang xem. Cả hai cần cùng
          cơ sở cổ phiếu. Chỉ tiêu thiếu giữ dấu gạch và ghi lý do ngay dưới.
        </p>
        {preview && (
          <p className="notice">
            Đang xem số chưa duyệt. Hệ thống không giả định năm còn thiếu bằng 0
            hoặc DPS/EPS cùng cơ sở.
          </p>
        )}
        <div className="analysis-table-scroll">
          <table className="analysis-table">
            <thead>
              <tr>
                <th>Năm lợi nhuận</th>
                <th>Cổ tức tiền mặt (đồng/cp)</th>
                <th>Cổ tức cổ phiếu (% từng đợt)</th>
                <th>EPS cơ bản (đồng/cp)</th>
                <th>Payout / tỷ lệ các đợt (%)</th>
              </tr>
            </thead>
            <tbody>
              {years.map((y) => (
                <tr key={y.year}>
                  <th>
                    {y.year}
                    {y.within_collection_period === false &&
                      " · Ngoài phạm vi bộ nguồn"}
                  </th>
                  <td>
                    <DividendMetric
                      cell={y.known_dps}
                      label={`Cổ tức ${y.year}`}
                    />
                    {y.known_dps.value !== null &&
                      (!y.coverage_confirmed ||
                        y.calculation_scope === "announced_installments") && (
                        <p className="support-text">
                          {y.annual_coverage?.status === "conflicting"
                            ? "Tổng các đợt chưa khớp chứng từ năm"
                            : y.source_review_status === "partially_reviewed"
                              ? `${y.components?.length || 0} khoản đã duyệt thuộc dữ liệu đang xem; còn khoản chưa duyệt`
                              : `${y.components?.length || 0} khoản đã ghi nhận; chưa xác nhận tổng năm`}
                        </p>
                      )}
                    {y.annual_confirmation && (
                      <p className="support-text">
                        <a
                          href={
                            apiUrl(
                              `/dividend-collections/${history.collection!.id}/sources/${y.annual_confirmation.source.sha256}`,
                            ) +
                            (y.annual_confirmation.page
                              ? `#page=${y.annual_confirmation.page}`
                              : "")
                          }
                          target="_blank"
                          rel="noreferrer"
                          title={
                            y.annual_confirmation.excerpt ||
                            y.annual_confirmation.document_title
                          }
                        >
                          Chứng từ tổng năm
                          {y.annual_confirmation.page
                            ? ` · trang ${y.annual_confirmation.page}`
                            : ""}
                        </a>
                      </p>
                    )}
                  </td>
                  <td>
                    <StockDividendCell
                      stock={y.stock_dividends}
                      collectionId={history.collection!.id}
                    />
                  </td>
                  <td>
                    <DividendMetric
                      cell={y.basic_eps}
                      label={`EPS ${y.year}`}
                    />
                    {y.basic_eps.source_selection?.used_source === "pdf" && (
                      <small> · PDF đính kèm</small>
                    )}
                    {y.basic_eps.value_origin === "calculated" && (
                      <small> · Tự tính</small>
                    )}
                    {y.basic_eps.source_column_role === "comparative" && (
                      <small> · Cột so sánh</small>
                    )}
                  </td>
                  <td
                    title={y.payout_percent.blockers
                      ?.map((r) => dividendReasons[r] || r)
                      .join("; ")}
                  >
                    <small>
                      {y.payout_percent.label || "Tỷ lệ cổ tức / EPS"}
                    </small>{" "}
                    <DividendMetric
                      cell={y.payout_percent}
                      label={`${y.payout_percent.label || "Tỷ lệ cổ tức / EPS"} ${y.year}`}
                      details={y.payout_basis?.events_requiring_reconciliation
                        ?.map(
                          (id) =>
                            history.basis_events.find((n) => n.notice_id === id)
                              ?.title || id,
                        )
                        .join("; ")}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {years
          .filter((y) => y.no_cash_policy)
          .map((y) => (
            <p key={y.year}>
              Năm {y.year}: không chia tiền mặt theo chứng từ đã đối chiếu.{" "}
              <a
                href={apiUrl(
                  `/dividend-collections/${history.collection!.id}/sources/${y.no_cash_policy!.source.sha256}`,
                )}
                target="_blank"
                rel="noreferrer"
              >
                Xem chứng từ
              </a>
              .
            </p>
          ))}
        {years
          .filter((y) => y.payout_percent.interpretation)
          .map((y) => (
            <p key={y.year} className="support-text">
              Năm {y.year}: {y.payout_percent.interpretation}
            </p>
          ))}
      </section>
      <section className="panel analysis-section">
        <h2>DPS trên cùng cơ sở cổ phiếu</h2>
        <p>
          {history.reference_basis?.kind === "cash_entitlement"
            ? "Cơ sở của đợt quyền tiền mặt ngày: "
            : "Ngày tham chiếu: "}
          <strong>{history.reference_basis_date || "chưa xác định"}</strong>.
          {history.reference_basis?.kind === "cash_entitlement"
            ? " Đợt quyền được chọn làm cơ sở giữ nguyên số nguồn; các đợt khác cần đối chiếu trước khi quy đổi."
            : " Quy đổi về cơ sở tại ngày đã chọn khi có đủ bằng chứng sự kiện."}
        </p>
        {years.some(
          (y) =>
            y.reference_dps.value !== null &&
            y.reference_dps.calculation_scope === "announced_installments",
        ) && (
          <p className="support-text">
            DPS tham chiếu có thể chỉ gồm các đợt đã ghi nhận. Tăng trưởng cả
            năm chỉ có số khi hai năm đều xác nhận tổng năm và đủ cơ sở quy đổi.
          </p>
        )}
        <div className="analysis-table-scroll">
          <table className="analysis-table">
            <thead>
              <tr>
                <th>Năm lợi nhuận</th>
                <th>DPS quy về cơ sở tham chiếu</th>
                <th>Chênh lệch cả năm (đồng/cp)</th>
                <th>Tăng trưởng cả năm (%)</th>
              </tr>
            </thead>
            <tbody>
              {years.map((y) => (
                <tr key={y.year}>
                  <th>{y.year}</th>
                  <td>
                    <DividendMetric
                      cell={y.reference_dps}
                      label={`DPS cùng cơ sở ${y.year}`}
                    />
                    {y.reference_dps.basis_method ===
                      "same_entitlement_basis" && (
                      <p className="support-text">Cùng đợt quyền, giữ số gốc</p>
                    )}
                  </td>
                  <td>
                    <DividendMetric
                      cell={
                        y.annual_changes?.delta || {
                          value: null,
                          status: "unavailable",
                          reason: "annual_comparison_not_confirmed",
                        }
                      }
                      label={`Chênh lệch cả năm ${y.year}`}
                    />
                  </td>
                  <td>
                    <DividendMetric
                      cell={
                        y.annual_changes?.growth || {
                          value: null,
                          status: "unavailable",
                          reason: "annual_comparison_not_confirmed",
                        }
                      }
                      label={`Tăng trưởng cả năm ${y.year}`}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="support-text">
          Tiền mặt bằng 0 đã được chứng từ xác nhận vẫn bằng 0 khi đổi cơ sở.
          Các phép điều chỉnh khác cần bằng chứng riêng; quyền mua/ESOP không
          dùng hệ số cổ phiếu miễn phí.
        </p>
        <FinancialChart
          years={years.map((y) => y.year)}
          unit="VND/share"
          series={[
            {
              name: "DPS trên cùng cơ sở cổ phiếu",
              values: years.map((y) => y.reference_dps.value),
            },
          ]}
          onPoint={() => {}}
        />
        {history.trend_summary && (
          <p>
            Chuỗi năm có công bố tiền mặt dương dài nhất trong dữ liệu đang xem:{" "}
            {history.trend_summary.longest_positive_streak_in_selection} năm.
            {history.trend_summary.annual_comparable_years !== undefined && (
              <>
                {" "}
                Có {history.trend_summary.annual_comparable_years}/
                {history.trend_summary.requested_years} năm xác nhận tổng năm và
                đủ cơ sở quy đổi. Chuỗi tổng năm tiền mặt dương đã xác nhận dài
                nhất:{" "}
                {
                  history.trend_summary
                    .longest_confirmed_positive_streak_in_selection
                }{" "}
                năm.
              </>
            )}{" "}
            Năm thiếu không được tính là 0; chuỗi quan sát chưa chứng minh cổ
            tức đều đặn ngoài giai đoạn này.
          </p>
        )}
        <details>
          <summary>Chênh lệch các đợt đã ghi nhận</summary>
          <p>
            So sánh số quan sát trên cùng cơ sở cổ phiếu; khi một năm chưa đủ
            đợt, số này chưa chứng minh tăng hoặc giảm cổ tức cả năm.
          </p>
          <div className="analysis-table-scroll">
            <table className="analysis-table">
              <thead>
                <tr>
                  <th>Năm lợi nhuận</th>
                  <th>Chênh lệch (đồng/cp)</th>
                  <th>Chênh lệch (%)</th>
                </tr>
              </thead>
              <tbody>
                {years.map((y) => (
                  <tr key={y.year}>
                    <th>{y.year}</th>
                    <td>
                      <DividendMetric
                        cell={y.changes.delta}
                        label={`Chênh lệch các đợt ${y.year}`}
                      />
                    </td>
                    <td>
                      <DividendMetric
                        cell={y.changes.growth}
                        label={`Chênh lệch các đợt (%) ${y.year}`}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
        <details>
          <summary>Bằng chứng của phép điều chỉnh và EPS</summary>
          {years.map((y) => (
            <div key={y.year}>
              <h3>Năm lợi nhuận {y.year}</h3>
              {y.plan_comparison && (
                <section>
                  <strong>Kế hoạch tiền mặt và mức đã công bố</strong>
                  <p>
                    {y.plan_comparison.reviewed_source
                      ? "Kế hoạch đã đối chiếu"
                      : "Kế hoạch trích từ nguồn"}
                    : {money(y.plan_comparison.planned_dps)} đồng/cp · Đã công
                    bố:{" "}
                    {money(
                      y.plan_comparison.announced_dps === undefined
                        ? y.known_dps.value
                        : y.plan_comparison.announced_dps,
                    )}{" "}
                    đồng/cp
                    {y.plan_comparison.as_of &&
                      ` · Dữ liệu đến ${y.plan_comparison.as_of}`}
                  </p>
                  <p>
                    Chênh lệch: {money(y.plan_comparison.difference)} đồng/cp ·
                    Tỷ lệ so với kế hoạch
                    {y.plan_comparison.status === "approved"
                      ? " (đã duyệt)"
                      : y.plan_comparison.status === "preview" ||
                          (y.plan_comparison.status === undefined && preview)
                        ? " (xem thử)"
                        : ""}
                    : {money(y.plan_comparison.percent)}%
                  </p>
                  {y.plan_comparison.percent != null &&
                    y.plan_comparison.annual_coverage_confirmed === false && (
                      <p>
                        Tỷ lệ tính trên các đợt đã công bố trong bộ nguồn. Độ
                        phủ cả năm chưa được xác nhận.
                      </p>
                    )}
                  <p>
                    {y.plan_comparison.schedule_changes} lần sửa lịch ·{" "}
                    {y.plan_comparison.canceled_installments} đợt hủy trong dữ
                    liệu đang xem.
                  </p>
                  {y.plan_comparison.reason && (
                    <p>{y.plan_comparison.reason}</p>
                  )}
                  {(y.plan_comparison.reviewed_source
                    ? [y.plan_comparison.reviewed_source]
                    : y.plan_comparison.sources
                  ).map((source, i) => (
                    <a
                      key={i}
                      target="_blank"
                      rel="noreferrer"
                      href={`${apiUrl(
                        `/dividend-collections/${history.collection?.id}/sources/${source.attachment_sha256}`,
                      )}#page=${source.page}`}
                    >
                      Trang {source.page} · {source.excerpt}{" "}
                    </a>
                  ))}
                </section>
              )}
              {y.annual_reconciliation &&
                y.annual_reconciliation.confirmed_total_dps !== null && (
                  <p>
                    Tổng số trích nguồn:{" "}
                    {money(y.annual_reconciliation.source_total_dps)}; tổng đang
                    dùng theo chế độ duyệt:{" "}
                    {money(y.annual_reconciliation.selected_total_dps)}; chứng
                    từ năm: {money(y.annual_reconciliation.confirmed_total_dps)}{" "}
                    đồng/cổ phiếu. Chỉ tổng số trích nguồn được đối chiếu với
                    chứng từ năm; phần chưa duyệt không vào tử số của chế độ đã
                    duyệt.
                  </p>
                )}
              {y.payout_basis?.events_requiring_reconciliation?.length ? (
                <p>
                  Cơ sở tính Payout cần đối chiếu từ{" "}
                  {y.payout_basis.period_start} đến{" "}
                  {y.payout_basis.through_date}:{" "}
                  {y.payout_basis.events_requiring_reconciliation
                    .map(
                      (id) =>
                        history.basis_events.find((n) => n.notice_id === id)
                          ?.title || id,
                    )
                    .join("; ")}
                  .
                </p>
              ) : null}
              {!!y.payout_basis?.reconciliation_requirements?.length && (
                <ul>
                  {y.payout_basis.reconciliation_requirements.map((item) => (
                    <li key={`${item.notice_id}-${item.reason}`}>
                      {history.basis_events.find(
                        (n) => n.notice_id === item.notice_id,
                      )?.title || item.notice_id}
                      : {dividendReasons[item.reason] || item.reason}.
                    </li>
                  ))}
                </ul>
              )}
              {y.reference_dps.basis_interval && (
                <p>
                  Khoảng cần đối chiếu: {y.reference_dps.basis_interval.start}{" "}
                  đến {y.reference_dps.basis_interval.end}.
                </p>
              )}
              {y.basis_chain.map((c, i) => (
                <p key={i}>
                  Thông báo {c.notice_id}: {money(c.raw_dps_vnd)} đồng/cổ phiếu
                  ÷ {c.factor}; sự kiện điều chỉnh:{" "}
                  {c.chain.join(" → ") || "cùng ngày/cơ sở, không quy đổi"}.
                </p>
              ))}
              {y.unresolved_basis_notice_ids?.length ? (
                <p>
                  Còn thiếu bằng chứng cho các sự kiện trong khoảng quy đổi:{" "}
                  {y.unresolved_basis_notice_ids
                    .map(
                      (id) =>
                        history.basis_events.find((n) => n.notice_id === id)
                          ?.title || id,
                    )
                    .join("; ")}
                  .
                </p>
              ) : null}
              <p>
                EPS {y.year}: {value(y.basic_eps)}.{" "}
                {y.basic_eps.source_column_role === "comparative"
                  ? `Đọc từ cột so sánh của BCTC ${y.basic_eps.source_fiscal_year}.`
                  : "Đọc từ BCTC của năm đang chọn."}
              </p>
              {onOpen && y.basic_eps.run_id && (
                <button
                  className="button"
                  onClick={() => onOpen(y.basic_eps.run_id!)}
                >
                  Xem BCTC chứa EPS
                </button>
              )}
              {y.basic_eps.source_selection && (
                <p>
                  EPS đang dùng từ{" "}
                  {y.basic_eps.source_selection.used_source === "pdf"
                    ? "PDF đính kèm"
                    : "bảng SSC"}
                  ; hai nguồn cùng phiên bản tài liệu. Ô SSC:{" "}
                  {y.basic_eps.source_selection.ssc_value === null
                    ? "chưa dùng được"
                    : money(y.basic_eps.source_selection.ssc_value)}
                  ; ô PDF:{" "}
                  {y.basic_eps.source_selection.pdf_value === null
                    ? "chưa dùng được"
                    : money(y.basic_eps.source_selection.pdf_value)}{" "}
                  đồng/cổ phiếu.
                  {y.basic_eps.source_selection.check.status === "different" &&
                    " Hai nguồn có chênh lệch; giữ cả hai số để đối chiếu."}
                </p>
              )}
              {y.basic_eps.version_context && (
                <p>
                  {y.basic_eps.version_context.status ===
                  "restatement_disclosed"
                    ? "BCTC năm sau có thuyết minh trình bày lại; giữ riêng số năm gốc và số so sánh."
                    : y.basic_eps.version_context.status ===
                        "unexplained_difference"
                      ? "Số năm gốc khác cột so sánh; chưa có bằng chứng giải thích đủ."
                      : "Giữ rõ phiên bản EPS đang sử dụng."}
                </p>
              )}
              {y.basic_eps.comparative_check && (
                <p>
                  EPS cột so sánh của năm sau:{" "}
                  {value(y.basic_eps.comparative_check.comparative)}.{" "}
                  {y.basic_eps.comparative_check.status === "matched"
                    ? "Khớp số năm gốc."
                    : "Không tự thay số năm gốc hoặc áp hệ số để làm khớp."}
                </p>
              )}
              {y.basic_eps.financial_inputs && (
                <FinancialDerivations
                  inputs={{
                    ...y.basic_eps.financial_inputs,
                    ...(y.basic_eps.calculation
                      ? {
                          calculated_basic_eps: {
                            ...y.basic_eps.calculation,
                            reconciliation: y.basic_eps.reconciliation,
                          },
                        }
                      : {}),
                  }}
                  codes={[
                    "net_income_parent",
                    "eps_total_deductions",
                    "eps_earnings",
                    "weighted_average_ordinary_shares",
                    "calculated_basic_eps",
                  ]}
                />
              )}
              <p>
                EPS tự tính cần tử số và cổ phiếu bình quân có nguồn. Số công bố
                hợp lệ vẫn xem được khi chưa đủ đầu vào tính lại.
              </p>
              {y.payout_basis?.method === "source_eps_note_and_bonus_chain" && (
                <p>
                  Payout dùng DPS{" "}
                  {y.payout_basis.numerator_dps
                    ? money(y.payout_basis.numerator_dps)
                    : "chưa có dữ liệu"}{" "}
                  đồng/cổ phiếu quy về cơ sở EPS tại{" "}
                  {y.payout_basis.eps_basis_date}, theo thuyết minh và chuỗi cổ
                  phiếu miễn phí. Tổng mức công bố và DPS trên cơ sở EPS được
                  giữ riêng.
                </p>
              )}
              {y.payout_percent.blockers?.length ? (
                <p>
                  Payout còn thiếu:{" "}
                  {[
                    ...new Set(
                      y.payout_percent.blockers.map(
                        (r) => dividendReasons[r] || r,
                      ),
                    ),
                  ].join("; ")}
                  .
                </p>
              ) : null}
            </div>
          ))}
        </details>
      </section>
      <section className="panel analysis-section">
        <h2>Các đợt quyền và lịch thanh toán</h2>
        <DividendPaymentTimeline history={history} />
        <ShareDistributionDetails
          events={history.share_distribution_events || []}
          collectionId={history.collection.id}
        />
        {!!history.missing_share_distribution_extractions?.length && (
          <p className="support-text">
            {dividendReasons.share_distribution_reparse_required}:{" "}
            {history.missing_share_distribution_extractions.join(", ")}.
          </p>
        )}
        <details>
          <summary>Chứng từ và thông báo sửa/hủy</summary>
          <DividendNotices
            collectionId={history.collection.id}
            notices={history.timeline.filter(
              (n) => n.kind !== "shareholder_meeting",
            )}
          />
        </details>
      </section>
    </>
  );
}
