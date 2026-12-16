import { useEffect, useRef, useState } from "react";
import {
  analysisReasons,
  type CashFlowAnalysis as CashFlowData,
  type CashFlowCheck,
} from "../analytics";
import { money } from "../formatting";
import {
  AnalysisValueView as Value,
  StatementEvidence,
} from "./AnalysisEvidence";

const checks: Record<string, string> = {
  matched: "Khớp chính xác",
  within_rounding_bound: "Trong giới hạn làm tròn giả định",
  different: "Có sai lệch cần đối chiếu",
  unavailable: "Chưa đủ dữ liệu đối chiếu",
};
function Check({ label, check }: { label: string; check: CashFlowCheck }) {
  return (
    <div className="cash-flow-check">
      <strong>
        {label}: {checks[check.status] || check.status}
      </strong>
      <p>
        Sai lệch = số báo cáo − số tính: <Value cell={check.residual} signed />
        {check.tolerance_vnd !== null &&
          ` · Giới hạn làm tròn: ${money(check.tolerance_vnd)} đồng`}
      </p>
    </div>
  );
}

export function CashFlowAnalysis({
  data,
  year,
  onYearChange,
  onOpen,
}: {
  data: CashFlowData;
  year: number;
  onYearChange: (year: string) => void;
  onOpen: (run: number) => void;
}) {
  const [selectedCode, setSelectedCode] = useState("");
  const detailRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (selectedCode)
      detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [selectedCode]);
  const p = data.periods.find((p) => p.year === year) || data.periods.at(-1);
  if (!p) return null;
  const current = p.current,
    previous = p.previous;
  const usesDividendSources = data.comparison_basis === "dividend_cash_inputs";
  const code =
    selectedCode in current.lines || selectedCode in current.groups
      ? selectedCode
      : data.operand_codes[0];
  const selectedCodes =
    code in current.groups
      ? data.operand_codes.filter((c) => current.lines[c].group === code)
      : [code];
  const selectStep = (stepCode: string) => {
    setSelectedCode(stepCode);
    if (stepCode === selectedCode)
      detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  // Chỉ chuyển Number để vẽ tọa độ; số, tổng và đóng góp đều do backend cung cấp.
  const bounds = current.steps.flatMap((s) => [
    Number(s.before),
    Number(s.after),
  ]);
  const lo = Math.min(0, ...bounds),
    hi = Math.max(0, ...bounds),
    span = hi - lo || 1;
  const y = (amount: string) => 220 - ((Number(amount) - lo) / span) * 180;
  return (
    <section
      className="panel analysis-section cash-flow-analysis"
      aria-label="Cầu nối lợi nhuận và dòng tiền"
    >
      <div className="analysis-actions">
        <div>
          <h2>Cầu nối LNTT → dòng tiền kinh doanh</h2>
          <p>
            Điều chỉnh lợi nhuận trước thuế thành CFO, giữ nguyên dấu từ BCLCTT.
          </p>
        </div>
        <label>
          Năm phân tích
          <select
            aria-label="Năm cầu nối CFO"
            value={p.year}
            onChange={(e) => onYearChange(e.target.value)}
          >
            {data.periods.map((p) => (
              <option key={p.year}>{p.year}</option>
            ))}
          </select>
        </label>
      </div>
      <p className="support-text">
        LNST được trình bày để đối chiếu, không phải điểm bắt đầu của cầu nối
        này. Đơn vị biểu đồ và bảng biến động: tỷ đồng.
      </p>
      <div className="cash-flow-summary">
        <p>
          LNST hợp nhất:{" "}
          <strong>
            <Value cell={current.net_income} />
          </strong>
        </p>
        <p>
          LNTT trên BCLCTT:{" "}
          <strong>
            <Value cell={current.lines["01"]} />
          </strong>
        </p>
        <p>
          CFO báo cáo:{" "}
          <strong>
            <Value cell={current.lines["20"]} />
          </strong>
        </p>
        <p>
          CFO tính từ các dòng:{" "}
          <strong>
            <Value cell={current.calculated_cfo} />
          </strong>
        </p>
      </div>
      {current.reason && (
        <p role="status">
          {analysisReasons[current.reason] || "Chưa có dữ liệu cầu nối phù hợp"}
        </p>
      )}
      <Check
        label="Đối chiếu tổng trung gian (08)"
        check={current.subtotal_check}
      />
      <Check label="Đối chiếu CFO (20)" check={current.reconciliation} />
      {!!current.issues.length && (
        <details open>
          <summary>
            Đầu vào còn thiếu hoặc cần kiểm tra ({current.issues.length})
          </summary>
          <ul>
            {current.issues.map((issue, i) => (
              <li key={`${issue.code}:${i}`}>
                {issue.code} · {issue.label}:{" "}
                {analysisReasons[issue.reason] || "Chưa đủ dữ liệu hợp lệ"}
              </li>
            ))}
          </ul>
        </details>
      )}
      {current.status === "mismatch" && (
        <p role="status" className="analysis-preview">
          Các dòng chưa khớp tổng công bố. Cần đối chiếu bảng SSC và chứng từ;
          không tự tạo khoản điều chỉnh để làm khớp.
        </p>
      )}
      {!!current.steps.length && (
        <figure className="financial-chart cash-flow-waterfall">
          <figcaption>
            Cầu nối theo nhóm · Tỷ đồng. Chọn một cột để xem các dòng nguồn.
            Dương/âm là ảnh hưởng lên CFO theo báo cáo.
          </figcaption>
          <svg
            viewBox="0 0 820 300"
            role="group"
            aria-label="Cầu nối LNTT đến CFO"
          >
            <line
              x1="20"
              x2="800"
              y1={y("0")}
              y2={y("0")}
              stroke="var(--chart-slate)"
            />
            {current.steps.map((s, i) => (
              <g
                key={s.code}
                tabIndex={0}
                role="button"
                aria-label={`${s.label}: ${money(s.value)} đồng`}
                onClick={() => selectStep(s.code)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    selectStep(s.code);
                  }
                }}
              >
                <title>{`${s.label}: ${money(s.value)} đồng`}</title>
                {/* Vùng bấm phủ cả cột, kể cả khoảng trống giữa thanh và nhãn. */}
                <rect
                  x={35 + i * 155}
                  y="20"
                  width="115"
                  height="250"
                  fill="transparent"
                  pointerEvents="all"
                />
                <rect
                  x={35 + i * 155}
                  y={Math.min(y(s.before), y(s.after))}
                  width="115"
                  height={Math.max(2, Math.abs(y(s.after) - y(s.before)))}
                  fill={
                    s.role === "total"
                      ? "var(--chart-green)"
                      : s.value.startsWith("-")
                        ? "var(--chart-amber)"
                        : "var(--chart-blue)"
                  }
                />
                <text
                  x={92 + i * 155}
                  y={Math.min(y(s.before), y(s.after)) - 9}
                  textAnchor="middle"
                >
                  {money(s.value, "billion")}
                </text>
                <text x={92 + i * 155} y="250" textAnchor="middle">
                  {i + 1}
                </text>
              </g>
            ))}
          </svg>
          <ol>
            {current.steps.map((s) => (
              <li key={s.code}>
                {s.label}: <strong>{money(s.value, "billion")} tỷ</strong>
              </li>
            ))}
          </ol>
        </figure>
      )}
      <h3>Biến động CFO so với năm trước</h3>
      <details>
        <summary>Đối chiếu số năm trước ({previous.year})</summary>
        <Check label="Tổng trung gian (08)" check={previous.subtotal_check} />
        <Check label="CFO (20)" check={previous.reconciliation} />
      </details>
      <p className="support-text">
        {usesDividendSources
          ? `So số năm ${current.year} từ bản #${current.run_id ?? "—"} với số năm ${previous.year} từ bản #${previous.run_id ?? "—"}.`
          : `So ${current.year} với ${previous.year} trong cùng bản #${current.run_id ?? "—"}. Cột so sánh có thể được trình bày lại; không thay số của báo cáo độc lập năm ${previous.year}.`}
      </p>
      <p>
        ΔCFO báo cáo:{" "}
        <strong>
          <Value cell={p.change.difference} signed />
        </strong>
      </p>
      {!p.change.complete && (
        <p role="status">
          Chưa xác nhận phân rã biến động đầy đủ: cần số của hai năm đủ dòng và
          đối chiếu được tổng.
        </p>
      )}
      <div
        className="analysis-table-scroll cash-flow-table"
        tabIndex={0}
        role="region"
        aria-label="Bảng đóng góp vào biến động CFO"
      >
        <table className="analysis-table cash-flow-changes">
          <thead>
            <tr>
              <th>Dòng cấu thành</th>
              <th>{previous.year}</th>
              <th>{current.year}</th>
              <th>Đóng góp vào ΔCFO</th>
            </tr>
          </thead>
          <tbody>
            {data.operand_codes.map((c) => (
              <tr key={c}>
                <th>
                  <button
                    className="cash-flow-line"
                    aria-pressed={selectedCodes.includes(c)}
                    onClick={() => selectStep(c)}
                  >
                    {c} · {current.lines[c].label}
                  </button>
                </th>
                {[
                  previous.lines[c],
                  current.lines[c],
                  p.change.contributions[c],
                ].map((v, i) => (
                  <td
                    key={i}
                    title={v.value ?? analysisReasons[v.reason || ""]}
                  >
                    {v.value === null ? (
                      <Value cell={v} />
                    ) : (
                      `${i === 2 && !v.value.startsWith("-") && v.value !== "0" ? "+" : ""}${money(v.value, "billion")}`
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        Phần chênh lệch chưa đối chiếu giữa hai cột:{" "}
        <Value cell={p.change.residual_difference} signed />. Khoản này là sai
        lệch số học, không phải nguyên nhân kinh tế.
      </p>
      <div className="analysis-factor-detail" ref={detailRef}>
        <h3>{current.groups[code]?.label || current.lines[code]?.label}</h3>
        {selectedCodes.map((line) => (
          <div key={line}>
            <strong>
              {line} · {current.lines[line].label}
            </strong>
            <p>
              {previous.year}: <Value cell={previous.lines[line]} /> →{" "}
              {current.year}: <Value cell={current.lines[line]} />
            </p>
            <p>
              Đóng góp = số năm nay − số cột năm trước:{" "}
              <Value
                cell={
                  line === "20"
                    ? p.change.difference
                    : p.change.contributions[line]
                }
                signed
              />
            </p>
          </div>
        ))}
        {current.run_id !== null && (
          <button className="button" onClick={() => onOpen(current.run_id!)}>
            Đối chiếu bản #{current.run_id}
          </button>
        )}
      </div>
      <h3>Truy xuất đầu vào và chứng từ</h3>
      {[current, previous].map((b) => (
        <StatementEvidence
          key={b.year}
          title={`${b.year} · ${
            b.source_column_role === "current"
              ? "Cột năm nay"
              : usesDividendSources
                ? "Cột so sánh của bản đã chọn"
                : "Cột năm trước cùng bản"
          }`}
          inputs={b.lines}
          runId={b.run_id}
          sourceHash={b.source_sha256}
          onOpen={onOpen}
          caption="Dòng 08 là tổng trung gian, dòng 20 là tổng CFO; chỉ dùng đối chiếu, không cộng cùng dòng cấu thành."
        />
      ))}
      <details>
        <summary>Công thức và giới hạn sử dụng</summary>
        <p>
          CFO tính = LNTT (01) + các dòng 02–07 + các dòng 09–17. Sai lệch = CFO
          báo cáo (20) − CFO tính.
        </p>
        {data.limitations.map((line) => (
          <p key={line}>{line}</p>
        ))}
      </details>
    </section>
  );
}
