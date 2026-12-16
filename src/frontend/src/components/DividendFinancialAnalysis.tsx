import { useState } from "react";
import { apiUrl } from "../api";
import { analysisReasons } from "../analytics";
import {
  dividendReasons,
  dividendRemedies,
  type DividendResult,
} from "../dividends";
import { CashCell, cashReasons } from "./CashCell";
import { CashScenarios } from "./CashScenarios";
import { FinancialChart } from "./FinancialChart";
import { FinancialDerivations } from "./FinancialDerivations";
import { CashFlowAnalysis } from "./CashFlowAnalysis";

type FinancialViewProps = {
  data: DividendResult;
  onOpen: (run: number) => void;
};

/** Chỉ trình bày kết quả API; không tính lại CFO, DPS hoặc mức bao phủ ở trình duyệt. */
export function DividendCashFlow({ data, onOpen }: FinancialViewProps) {
  const [chosenYear, setChosenYear] = useState<number | null>(null);
  const [showBridge, setShowBridge] = useState(false);
  const summary = data.cash_sustainability;
  const year = chosenYear ?? summary?.lowest_residual_year ?? data.years.at(-1);
  const change = summary?.changes.find((item) => item.year === year);
  const bridge = data.selected_year_cash_flow;
  const bridgePeriod = bridge?.periods.find((item) => item.year === year);
  const point = data.points.find((item) => item.year === year);
  const bridgeAvailable =
    bridgePeriod?.current.run_id != null &&
    bridgePeriod.current.run_id === point?.run_id &&
    (!change || change.previous_run_id === bridgePeriod.previous.run_id);
  return (
    <section className="panel analysis-section">
      <h2>Tiền thực chi trong năm tài chính · {data.ticker}</h2>
      <p className="support-text">
        Đơn vị bảng: tỷ đồng; tỷ số: lần. Khoản phân phối là cổ tức/lợi nhuận
        trả cho chủ sở hữu theo BCLCTT hợp nhất, chưa tách cổ tức phổ thông.
      </p>
      <div className="analysis-table-scroll">
        <table className="analysis-table">
          <thead>
            <tr>
              <th>Chỉ tiêu</th>
              {data.years.map((y) => (
                <th key={y}>{y}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {["inputs", "calculations"].flatMap((group) =>
              Object.entries(data.points[0][group as "inputs" | "calculations"])
                .filter(([code]) => code !== "coverage")
                .map(([code, v]) => (
                  <tr key={code}>
                    <th>{v.label}</th>
                    {data.points.map((p) => (
                      <td key={p.year}>
                        <CashCell
                          value={p[group as "inputs" | "calculations"][code]}
                        />
                      </td>
                    ))}
                  </tr>
                )),
            )}
          </tbody>
        </table>
      </div>
      {summary && (
        <div className="analysis-factor-detail">
          <h3>Khả năng bao phủ tiền phân phối</h3>
          <p>
            Có đủ số để tính {summary.evaluated_years.length}/
            {data.years.length} năm.
            {summary.shortfall_years.length > 0
              ? ` Dòng tiền sau hai khoản chi âm vào năm ${summary.shortfall_years.join(", ")}.`
              : summary.evaluated_years.length > 0
                ? " Số dư sau hai khoản chi không âm ở các năm tính được."
                : ""}
          </p>
          <label>
            Năm cần giải thích{" "}
            <select
              value={year}
              onChange={(event) => setChosenYear(Number(event.target.value))}
            >
              {data.years.map((item) => (
                <option key={item}>{item}</option>
              ))}
            </select>
          </label>
          {change ? (
            <dl>
              <dt>Thay đổi số dư so với {change.previous_year} (tỷ đồng)</dt>
              <dd>
                <CashCell value={change.change} />
              </dd>
              <dt>Do thay đổi dòng tiền kinh doanh</dt>
              <dd>
                <CashCell value={change.effects.cfo} />
              </dd>
              <dt>Do thay đổi tiền chi đầu tư</dt>
              <dd>
                <CashCell value={change.effects.capex} />
              </dd>
              <dt>Do thay đổi tiền chi cho chủ sở hữu</dt>
              <dd>
                <CashCell value={change.effects.distribution} />
              </dd>
            </dl>
          ) : (
            <p>Cần đủ số của hai năm liên tiếp để giải thích thay đổi số dư.</p>
          )}
          {bridge && year !== undefined && bridgeAvailable && (
            <>
              <button
                className="button"
                aria-expanded={showBridge}
                onClick={() => setShowBridge((open) => !open)}
              >
                {showBridge
                  ? "Thu gọn cầu nối CFO"
                  : "Xem các khoản làm CFO thay đổi"}
              </button>
              {showBridge && (
                <CashFlowAnalysis
                  data={bridge}
                  year={year}
                  onYearChange={(selected) => setChosenYear(Number(selected))}
                  onOpen={onOpen}
                />
              )}
            </>
          )}
          {point && year !== undefined && (
            <CashScenarios key={year} year={year} inputs={point.inputs} />
          )}
        </div>
      )}
      {data.points[0].financial_context && (
        <>
          <h3>Bối cảnh tài chính từ BCTC đang dùng</h3>
          <div className="analysis-table-scroll">
            <table className="analysis-table">
              <thead>
                <tr>
                  <th>Chỉ tiêu (tỷ đồng)</th>
                  {data.years.map((y) => (
                    <th key={y}>{y}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {Object.entries(data.points[0].financial_context).map(
                  ([code, v]) => (
                    <tr key={code}>
                      <th>{v.label}</th>
                      {data.points.map((p) => (
                        <td key={p.year}>
                          <CashCell value={p.financial_context![code]} />
                        </td>
                      ))}
                    </tr>
                  ),
                )}
              </tbody>
            </table>
          </div>
          <p className="support-text">
            Tiền cuối năm là số dư hợp nhất, chưa xác nhận tiền sẵn sàng chia
            tại công ty mẹ hoặc khả năng duy trì cổ tức.
          </p>
        </>
      )}
      <details>
        <summary>Đối chiếu CFO với tổng hai khoản chi</summary>
        <p>
          CFO / (chi đầu tư + khoản phân phối gộp) chỉ đối chiếu các khoản trong
          BCLCTT cùng kỳ, chưa là tỷ lệ bao phủ cổ tức cổ đông công ty mẹ hoặc
          kết luận khả năng duy trì.
        </p>
        {data.points.map((p) => (
          <p key={p.year}>
            {p.year}: <CashCell value={p.calculations.coverage} />
          </p>
        ))}
      </details>
      {data.points.map((p) => (
        <p key={p.year}>
          {p.year}:{" "}
          {p.interpretation || "Chưa đủ đầu vào để đối chiếu cả hai khoản chi."}
          {p.source_column_role === "comparative" &&
            ` Đọc cột so sánh của BCTC năm ${p.source_fiscal_year}; trạng thái duyệt theo báo cáo chứa số.`}
        </p>
      ))}
      <FinancialChart
        years={data.years}
        unit="VND"
        series={["cfo", "capex", "distribution"].map((code) => ({
          name: data.points[0].inputs[code].label!,
          values: data.points.map((p) => p.inputs[code].value),
        }))}
        onPoint={(_, i) => {
          const id = data.points[i].run_id;
          if (id) onOpen(id);
        }}
      />
    </section>
  );
}

export function DividendEvidence({
  data,
  onOpen,
  onManage,
}: FinancialViewProps & { onManage: () => void }) {
  return (
    <details className="panel analysis-section">
      <summary>Chi tiết đầu vào và công thức</summary>
      {data.history.data_source_policy && (
        <section aria-label="Quy tắc chọn nguồn dữ liệu">
          <h3>Quy tắc chọn nguồn của bộ dữ liệu</h3>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Nhóm dữ liệu</th>
                  <th>Nguồn thu cố định</th>
                </tr>
              </thead>
              <tbody>
                {data.history.data_source_policy.assignments.map((group) => (
                  <tr key={group.provider}>
                    <td>{group.label}</td>
                    <td>
                      {group.provider === "ssc_table"
                        ? "Bảng SSC"
                        : group.provider === "cafef"
                          ? "CafeF"
                          : group.provider.toUpperCase()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.history.data_source_policy.rules.map((rule) => (
            <p key={rule}>{rule}</p>
          ))}
        </section>
      )}
      {data.financial_source_plan?.map((source) => (
        <p key={source.year}>
          {source.year}:{" "}
          {source.primary_source === "ssc_table" ? "Bảng SSC" : "Bảng từ PDF"}{" "}
          <button
            className="button"
            onClick={() => onOpen(source.primary_run_id)}
          >
            Xem dữ liệu nguồn
          </button>
          {source.attachment_sha256 && (
            <a
              className="button"
              href={apiUrl(
                `/reports/${source.primary_run_id}/source?attachment=true`,
              )}
              target="_blank"
              rel="noreferrer"
            >
              PDF đối chiếu thủ công
            </a>
          )}
          {source.supplement_run_id && (
            <>
              {" "}
              · PDF bổ sung{" "}
              <button
                className="button"
                onClick={() => onOpen(source.supplement_run_id!)}
              >
                Xem dữ liệu bổ sung
              </button>
            </>
          )}
          {source.manual_checks_by_year
            ?.filter((check) => check.reasons.length > 0)
            .map((check) => (
              <span className="support-text" key={check.year}>
                {" "}
                · Cần đối chiếu thủ công {check.year}:{" "}
                {check.reasons
                  .map(
                    (reason) =>
                      dividendReasons[reason] ||
                      analysisReasons[reason] ||
                      reason,
                  )
                  .join("; ")}
                .
              </span>
            ))}
        </p>
      ))}
      <section className="panel analysis-section">
        <h2>Chỉ tiêu nào tính được, chỉ tiêu nào đang thiếu dữ liệu?</h2>
        <p>
          Phần này giải thích dữ liệu dùng cho kết quả, không đánh giá doanh
          nghiệp tốt hay xấu. Trong chế độ xem thử, các số tính được vẫn chưa là
          số đã xác nhận.
        </p>
        <button className="button" onClick={onManage}>
          Đến quản lý dữ liệu cổ tức
        </button>
        <p className="support-text">
          Hiển thị dữ kiện còn thiếu và các mâu thuẫn nguồn đã phát hiện. Duyệt
          dữ liệu không tự bổ sung chứng từ hoặc sửa số liệu.
        </p>
        <div className="dividend-requirements">
          {data.data_requirements.map((r) => {
            const groups = new Map<string, number[]>();
            for (const b of r.blockers) {
              const years = groups.get(b.reason) || [];
              if (b.year !== null) years.push(b.year);
              groups.set(b.reason, years);
            }
            return (
              <article key={r.function} className="dividend-requirement">
                <h3>{r.label}</h3>
                <p>
                  <strong>
                    {r.status === "available"
                      ? "Tính được trong giai đoạn chọn"
                      : r.status === "partial"
                        ? "Có dữ liệu một phần"
                        : "Chưa có kết quả đủ điều kiện"}
                  </strong>
                </p>
                {r.facts.map((f) => (
                  <p key={f}>{f}</p>
                ))}
                {r.source_checks
                  .filter((c) => c.status !== "missing")
                  .map((c) => (
                    <div
                      className={
                        c.required === false
                          ? "support-text"
                          : "dividend-blocker"
                      }
                      key={c.field}
                    >
                      <p>
                        <strong>
                          {c.required === false &&
                            "Đối chiếu bổ sung, không chặn phép tính: "}
                          {c.status === "available"
                            ? `${c.field === "ex_date" ? "Ngày không hưởng quyền" : "Chứng từ chính sách"}: đã có tham chiếu nguồn cho ${c.present_notice_ids.length} thông báo`
                            : dividendReasons[c.reason || ""] ||
                              "Chưa xác định phạm vi nguồn"}
                        </strong>
                      </p>
                      {c.reason && <p>{dividendRemedies[c.reason]}</p>}
                    </div>
                  ))}
                {[...groups].map(([reason, years]) => (
                  <div className="dividend-blocker" key={reason}>
                    <p>
                      <strong>
                        {years.length > 0 ? `${years.join(", ")} · ` : ""}
                        {dividendReasons[reason] ||
                          cashReasons[reason] ||
                          "Thiếu đầu vào phù hợp"}
                      </strong>
                    </p>
                    <p>
                      {dividendRemedies[reason] ||
                        "Đối chiếu dữ liệu và chứng từ của năm này trong Quản lý dữ liệu; bổ sung đầu vào còn thiếu trước khi tính lại."}
                    </p>
                  </div>
                ))}
              </article>
            );
          })}
        </div>
      </section>
      <section className="panel analysis-section">
        <h2>Công thức và chứng từ</h2>
        <ul>
          {Object.values(data.points[0].calculations).map((v) => (
            <li key={v.formula}>
              {v.label}: <code>{v.formula}</code>
            </li>
          ))}
        </ul>
        <p>
          CFO giữ nguyên dấu. Hai dòng chi được đổi từ số âm sang độ lớn sau khi
          kiểm mã và tên dòng. Tỷ số chỉ áp dụng khi tổng chi lớn hơn 0.
        </p>
        {data.points.map((p) => (
          <details key={p.year}>
            <summary>
              {p.year} · {p.run_id ? `Bản #${p.run_id}` : "Thiếu báo cáo"}
            </summary>
            {p.run_id && (
              <>
                <button className="button" onClick={() => onOpen(p.run_id!)}>
                  Xem bản dữ liệu
                </button>{" "}
                <a
                  className="button"
                  href={apiUrl(`/reports/${p.run_id}/source`)}
                  target="_blank"
                  rel="noreferrer"
                >
                  Chứng từ nguồn
                </a>
                <p>
                  SHA-256: <code>{p.source_sha256}</code>
                </p>
              </>
            )}
            {Object.entries(p.inputs).map(([code, v]) => (
              <div key={code}>
                <h3>{v.label}</h3>
                <p>{v.definition}</p>
                <CashCell value={v} />
                {v.evidence?.statement_key && (
                  <p>
                    {v.evidence.statement_key} · Dòng {v.evidence.row_code}:{" "}
                    {v.evidence.row_label}
                  </p>
                )}
                {v.evidence?.columns?.map((c, i) => (
                  <p key={i}>
                    {c.label}: gốc {c.raw_value || "trống"}; dùng{" "}
                    {c.used_value || "trống"}
                  </p>
                ))}
              </div>
            ))}
            {p.financial_inputs && (
              <>
                <h3>Đối chiếu và bổ sung CFO từ bảng lưu chuyển tiền tệ</h3>
                <p>
                  Chỉ dùng các dòng cùng kỳ và phương pháp. Dòng đầu tư thuần
                  không thay thế tiền chi mua tài sản; khoản phân phối gộp không
                  thay thế DPS.
                </p>
                <FinancialDerivations
                  inputs={p.financial_inputs}
                  codes={[
                    "net_cash_flow",
                    "investing_cash_flow",
                    "financing_cash_flow",
                    "cfo",
                  ]}
                />
              </>
            )}
          </details>
        ))}
        {data.limitations.map((line) => (
          <p className="support-text" key={line}>
            {line}
          </p>
        ))}
      </section>
    </details>
  );
}
