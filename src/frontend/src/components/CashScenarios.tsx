import { useState } from "react";
import { post } from "../api";
import { billionToVnd, money } from "../formatting";
import type { CashValue } from "../dividends";
import { CashCell } from "./CashCell";

const INPUTS = ["cfo", "capex", "distribution"] as const;
type InputCode = (typeof INPUTS)[number];
type Assumption = Record<InputCode, string>;
type ScenarioResult = {
  label: string;
  calculations: Record<string, CashValue>;
};
const MAX_SCENARIOS = 3;

/**
 * F07.1/F07.2: thử giả định CFO, chi đầu tư và chi phân phối của một năm.
 * Backend tính bằng cùng công thức G02; kết quả chỉ hiện trên màn hình, không lưu
 * và không thay số đã duyệt.
 */
export function CashScenarios({
  year,
  inputs,
}: {
  year: number;
  inputs: Record<string, CashValue>;
}) {
  const actual = Object.fromEntries(
    INPUTS.map((code) => [code, inputs[code]?.value ?? null]),
  ) as Record<InputCode, string | null>;
  const startText = () =>
    Object.fromEntries(
      INPUTS.map((code) => [code, money(actual[code], "billion")]),
    ) as Assumption;
  const [scenarios, setScenarios] = useState<Assumption[]>(() => [startText()]);
  const [results, setResults] = useState<ScenarioResult[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (INPUTS.some((code) => actual[code] === null)) return null;

  // Ô chưa sửa gửi đúng số đồng của BCTC, tránh lệch do làm tròn tới triệu đồng khi hiển thị.
  const vnd = (code: InputCode, text: string) =>
    text === money(actual[code], "billion") ? actual[code] : billionToVnd(text);
  const parsed = scenarios.map((s) =>
    Object.fromEntries(INPUTS.map((code) => [code, vnd(code, s[code])])),
  ) as Record<InputCode, string | null>[];
  const invalid = parsed.some((s) =>
    INPUTS.some(
      (code) =>
        s[code] === null || (code !== "cfo" && s[code]!.startsWith("-")),
    ),
  );

  function edit(index: number, code: InputCode, text: string) {
    setResults(null);
    setScenarios((items) =>
      items.map((item, i) => (i === index ? { ...item, [code]: text } : item)),
    );
  }
  async function calculate() {
    setBusy(true);
    setError("");
    try {
      const body = {
        scenarios: [
          { label: `Thực tế ${year}`, ...actual },
          ...parsed.map((s, i) => ({ label: `Kịch bản ${i + 1}`, ...s })),
        ],
      };
      const data = await post<{ scenarios: ScenarioResult[] }>(
        "/cash-scenarios",
        body,
      );
      setResults(data.scenarios);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Không tính được kịch bản");
    } finally {
      setBusy(false);
    }
  }

  const rows = results ? Object.entries(results[0].calculations) : [];
  return (
    <div className="cash-scenarios">
      <h3>Thử kịch bản dòng tiền · {year}</h3>
      <p className="support-text">
        Nhập giả định theo tỷ đồng (dấu phẩy cho phần thập phân). Kết quả là
        phép tính trên giả định, không phải dự báo, không thay số đã duyệt và
        không được lưu.
      </p>
      <div
        className="analysis-table-scroll"
        role="region"
        tabIndex={0}
        aria-label={`Kịch bản dòng tiền năm ${year}`}
      >
        <table className="analysis-table">
          <thead>
            <tr>
              <th>Chỉ tiêu</th>
              <th>Thực tế {year}</th>
              {scenarios.map((_, i) => (
                <th key={i}>
                  Kịch bản {i + 1}
                  {scenarios.length > 1 && (
                    <button
                      className="text-button"
                      onClick={() => {
                        setResults(null);
                        setScenarios((items) =>
                          items.filter((_, j) => j !== i),
                        );
                      }}
                    >
                      Bỏ
                    </button>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {INPUTS.map((code) => (
              <tr key={code}>
                <th>{inputs[code].label}</th>
                <td>{money(actual[code], "billion")}</td>
                {scenarios.map((s, i) => {
                  const value = parsed[i][code];
                  const delta =
                    value !== null && value !== actual[code]
                      ? (BigInt(value) - BigInt(actual[code]!)).toString()
                      : null;
                  return (
                    <td key={i}>
                      <input
                        className="cash-scenario-input"
                        inputMode="decimal"
                        aria-label={`${inputs[code].label} · Kịch bản ${i + 1}`}
                        aria-invalid={value === null || undefined}
                        value={s[code]}
                        onChange={(e) => edit(i, code, e.target.value)}
                      />
                      {delta && (
                        <small>
                          {delta.startsWith("-") ? "" : "+"}
                          {money(delta, "billion")} so với thực tế
                        </small>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
            {rows.map(([code, first]) => (
              <tr key={code}>
                <th>{first.label}</th>
                {results!.map((item) => (
                  <td key={item.label}>
                    <CashCell value={item.calculations[code]} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {invalid && (
        <p className="error" role="alert">
          Có ô chưa đúng định dạng. Chi đầu tư và chi phân phối nhập số chi
          dương.
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="cash-scenario-actions">
        <button
          className="button"
          disabled={scenarios.length >= MAX_SCENARIOS}
          onClick={() => {
            setResults(null);
            setScenarios((items) => [...items, startText()]);
          }}
        >
          Thêm kịch bản
        </button>
        <button
          className="button primary"
          disabled={invalid || busy}
          onClick={calculate}
        >
          {busy ? "Đang tính…" : "Tính kịch bản"}
        </button>
      </div>
    </div>
  );
}
