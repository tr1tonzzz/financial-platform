import { apiUrl } from "../api";
import {
  dividendReasons,
  shareDistributionLabels,
  type ShareDistribution,
  type StockDividendYear,
} from "../dividends";
import { DividendMetric } from "./DividendMetric";

export function StockDividendCell({
  stock,
  collectionId,
}: {
  stock?: StockDividendYear;
  collectionId: number;
}) {
  if (!stock?.items.length)
    return (
      <DividendMetric
        cell={{
          value: null,
          status: "unavailable",
          reason: stock?.reason || "share_distribution_reparse_required",
        }}
        label="Cổ tức cổ phiếu"
      />
    );
  return (
    <>
      {stock.items.map((item) => (
        <p key={item.id}>
          <DividendMetric
            cell={item.ratio_percent}
            label={`Cổ tức cổ phiếu ${item.profit_year}`}
          />
          {item.ratio_percent.value !== null && "%"}{" "}
          <a
            href={apiUrl(
              `/dividend-collections/${collectionId}/sources/${item.source.sha256}`,
            )}
            target="_blank"
            rel="noreferrer"
            title={item.source_heading}
          >
            Đợt ĐKCC {item.record_date || "chưa rõ"}
          </a>
          {item.ratio_percent.status === "preview" && (
            <small> · Chưa là số đã xác nhận</small>
          )}
        </p>
      ))}
    </>
  );
}

export function ShareDistributionDetails({
  events,
  collectionId,
}: {
  events: ShareDistribution[];
  collectionId: number;
}) {
  if (!events.length) return null;
  return (
    <>
      <h3>Quyền cổ phiếu theo từng đợt</h3>
      <p className="support-text">
        Tỷ lệ là CP mới trên CP đang sở hữu, không phải tiền mặt hoặc lợi suất.
        Mỗi đợt giữ riêng; phát hành tăng vốn không được gán thành cổ tức của
        một năm lợi nhuận.
      </p>
      <div className="analysis-table-scroll">
        <table className="analysis-table">
          <thead>
            <tr>
              <th>Loại quyền</th>
              <th>Năm lợi nhuận</th>
              <th>Tỷ lệ (%)</th>
              <th>Ngày GDKHQ</th>
              <th>Ngày ĐKCC</th>
              <th>Hạch toán theo thông báo</th>
              <th>Giao dịch theo thông báo</th>
            </tr>
          </thead>
          <tbody>
            {events.map((e) => (
              <tr key={e.id}>
                <th>
                  <a
                    href={apiUrl(
                      `/dividend-collections/${collectionId}/sources/${e.source.sha256}`,
                    )}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {shareDistributionLabels[e.distribution_kind] ||
                      e.distribution_kind}
                  </a>
                </th>
                <td>
                  {e.profit_year ??
                    (e.distribution_kind === "stock_dividend"
                      ? "Chưa xác định"
                      : "Không gán năm lợi nhuận")}
                </td>
                <td>
                  <DividendMetric
                    cell={e.ratio_percent}
                    label={`Tỷ lệ quyền ${e.notice_id}`}
                  />
                </td>
                <td>{e.ex_date || "—"}</td>
                <td>{e.record_date || "—"}</td>
                <td>{e.credit_date || "—"}</td>
                <td>{e.trading_date || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="support-text">
        Ngày chốt quyền không phải ngày cổ phiếu được giao dịch. Các mốc trên là
        thông tin từ chứng từ, chưa xác nhận cổ phiếu thực nhận trong tài khoản.
      </p>
      <details>
        <summary>Tỷ lệ, phần lẻ và bằng chứng từng đợt</summary>
        {events.map((e) => (
          <div key={e.id}>
            <h4>{e.title}</h4>
            <p>{e.source_heading}</p>
            {e.ratio?.source_texts.map((text, i) => (
              <p key={i}>{text}</p>
            ))}
            {e.rounding_terms.length ? (
              e.rounding_terms.map((text, i) => <p key={i}>{text}</p>)
            ) : (
              <p>
                Chưa trích được điều khoản xử lý phần lẻ; không mô phỏng số cổ
                phiếu nhận được.
              </p>
            )}
            {e.reasons.map((r) => (
              <p key={r}>{dividendReasons[r] || r}</p>
            ))}
            {!!e.completion_evidence?.length && (
              <div>
                <p>
                  Thông báo hạch toán/giao dịch có cùng ĐKCC để đối chiếu; chưa
                  tự xác nhận thuộc cùng đợt phát hành:
                </p>
                {e.completion_evidence.map((c) => (
                  <p key={c.notice_id}>
                    <a
                      href={apiUrl(
                        `/dividend-collections/${collectionId}/sources/${c.source.sha256}`,
                      )}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Thông báo {c.notice_id}
                    </a>
                    : hạch toán {c.credit_date || "chưa có"}; giao dịch{" "}
                    {c.trading_date || "chưa có"}.
                  </p>
                ))}
              </div>
            )}
            {e.completion_status === "conflicting" && (
              <p>
                Các chứng từ hạch toán/giao dịch có mốc khác nhau; cần đối chiếu
                trước khi chọn ngày.
              </p>
            )}
          </div>
        ))}
      </details>
    </>
  );
}
