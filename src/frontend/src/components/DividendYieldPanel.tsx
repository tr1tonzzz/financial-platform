import { useEffect, useState } from "react";
import type { DividendYield } from "../dividends";
import { dividendReasons } from "../dividends";
import { money, vndInput } from "../formatting";
import { DividendMetric } from "./DividendMetric";

// DPS sau khi chia hệ số thưởng và lợi suất có phần lẻ; chỉ làm tròn khi hiển thị.
const decimalText = (value: string | null) =>
  value === null
    ? "—"
    : Number(value).toLocaleString("vi-VN", { maximumFractionDigits: 2 });

/** Lợi suất cổ tức tiền mặt trên giá người dùng nhập; số do máy chủ tính. */
export function DividendYieldPanel({
  result,
  price,
  onApply,
  disabled,
}: {
  result: DividendYield | undefined;
  price: string;
  onApply: (price: string) => void;
  disabled: boolean;
}) {
  const [draft, setDraft] = useState(price ? money(price) : "");
  useEffect(() => setDraft(price ? money(price) : ""), [price]);
  const parsed = vndInput(draft);
  const trailing = result?.trailing_12m;
  return (
    <section className="panel analysis-section" aria-labelledby="yield-title">
      <h2 id="yield-title">Lợi suất cổ tức theo giá nhập</h2>
      <p className="support-text">
        Hệ thống không thu giá thị trường. Nhập giá cổ phiếu bạn đang cân nhắc
        mua để quy cổ tức tiền mặt thành tỷ lệ trên vốn bỏ ra. Ngày giá là ngày
        cơ sở cổ phiếu tham chiếu nếu bạn đã đặt, nếu không là hôm nay.
      </p>
      <form
        className="analysis-actions"
        onSubmit={(e) => {
          e.preventDefault();
          if (parsed) onApply(parsed);
        }}
      >
        <label>
          Giá cổ phiếu (đồng/cp)
          <input
            inputMode="numeric"
            aria-label="Giá cổ phiếu để tính lợi suất"
            value={draft}
            placeholder="Ví dụ 61.500"
            onChange={(e) => setDraft(e.target.value)}
            aria-invalid={Boolean(draft) && !parsed}
          />
        </label>
        <button className="button" disabled={disabled || !parsed}>
          Tính lợi suất
        </button>
        {price && (
          <button
            type="button"
            className="button"
            disabled={disabled}
            onClick={() => onApply("")}
          >
            Bỏ giá
          </button>
        )}
      </form>
      {draft && !parsed && (
        <p role="alert">Nhập giá là số nguyên dương, đơn vị đồng.</p>
      )}
      {result?.status === "available" && (
        <>
          <p className="support-text">
            Giá {money(result.price_vnd)} đồng tại ngày {result.price_date}. DPS
            được quy về số cổ phiếu tại ngày giá: đợt chốt quyền trước một đợt
            thưởng cổ phiếu được chia cho hệ số thưởng.
          </p>
          {trailing && (
            <div className="key-figures">
              <div className="key-figure key-figure-static">
                <span className="key-figure-label">
                  Lợi suất 12 tháng gần nhất
                </span>
                <strong>
                  {trailing.value_percent !== null
                    ? `${decimalText(trailing.value_percent)}%`
                    : "—"}
                </strong>
                <small className="key-figure-label">
                  {trailing.dps_vnd !== null
                    ? `${decimalText(trailing.dps_vnd)} đồng/cp, ĐKCC từ ${trailing.window.start} đến ${trailing.window.end}`
                    : [
                        dividendReasons[trailing.reason || ""] ||
                          trailing.reason,
                        trailing.blocking_event_ids.length &&
                          `(thông báo ${trailing.blocking_event_ids.join(", ")})`,
                      ]
                        .filter(Boolean)
                        .join(" ")}
                </small>
              </div>
            </div>
          )}
          {trailing?.warnings.map((w) => (
            <p key={w} className="notice">
              {dividendReasons[w] || w}
              {w === "unapproved_cash_notices_in_window" &&
                ` (thông báo ${trailing.excluded_notice_ids.join(", ")})`}
            </p>
          ))}
          <div className="analysis-table-scroll">
            <table className="analysis-table">
              <thead>
                <tr>
                  <th>Năm lợi nhuận</th>
                  <th>DPS ở bảng lịch sử (đ/cp)</th>
                  <th>DPS tại ngày giá (đ/cp)</th>
                  <th>Lợi suất (%)</th>
                </tr>
              </thead>
              <tbody>
                {result.years.map((row) => (
                  <tr key={row.year}>
                    <th>{row.year}</th>
                    <td>{decimalText(row.source_dps_vnd)}</td>
                    <td>
                      {decimalText(row.dps_vnd)}
                      {row.dps_vnd !== null &&
                        row.basis_event_ids.length > 0 && (
                          <p className="support-text">
                            Đã chia hệ số thưởng (thông báo{" "}
                            {row.basis_event_ids.join(", ")})
                          </p>
                        )}
                    </td>
                    <td>
                      {row.value_percent !== null ? (
                        decimalText(row.value_percent)
                      ) : (
                        <DividendMetric
                          cell={{
                            value: null,
                            status: row.status,
                            reason: row.reason,
                          }}
                          label={`Lợi suất ${row.year}`}
                          details={
                            row.blocking_event_ids.length
                              ? `Thông báo ${row.blocking_event_ids.join(", ")}`
                              : undefined
                          }
                        />
                      )}
                      {row.value_percent !== null &&
                        row.calculation_scope === "announced_installments" && (
                          <p className="support-text">
                            Chỉ gồm các đợt đã công bố
                          </p>
                        )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className="support-text">
            {result.limitations?.map((l) => (
              <li key={l}>{l}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
