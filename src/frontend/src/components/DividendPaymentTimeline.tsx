import { useState } from "react";
import { apiUrl } from "../api";
import { money } from "../formatting";
import { dividendReasons, type DividendHistoryResult } from "../dividends";

export function DividendPaymentTimeline({
  history,
}: {
  history: DividendHistoryResult;
}) {
  const [view, setView] = useState<"profit" | "payment">("profit");
  if (!history.collection) return null;
  const rows = history.payment_timeline;
  if (!rows) return <p>Chưa có lịch quyền do máy chủ cung cấp.</p>;
  if (!rows.length && !history.payment_year_groups?.length)
    return (
      <p>
        {history.payment_timeline_state === "confirmed_no_cash"
          ? "Các năm đang xem đã xác nhận không chia tiền mặt."
          : "Chưa có đợt tiền mặt thuộc dữ liệu đang xem; chưa kết luận cổ tức bằng 0."}
      </p>
    );
  return (
    <>
      <label>
        Cách xem lịch{" "}
        <select
          aria-label="Cách xem lịch cổ tức"
          value={view}
          onChange={(e) => setView(e.target.value as "profit" | "payment")}
        >
          <option value="profit">Theo năm lợi nhuận</option>
          <option value="payment">Theo năm thanh toán</option>
        </select>
      </label>
      {view === "payment" ? (
        <DividendPaymentCalendar history={history} />
      ) : (
        <PaymentRows rows={rows} collectionId={history.collection.id} />
      )}
      <p className="support-text">
        Lịch công bố chưa xác nhận tiền đã thực nhận. Bấm số tiền để đối chiếu
        thông báo của đợt.
      </p>
    </>
  );
}

export function DividendPaymentCalendar({
  history,
}: {
  history: DividendHistoryResult;
}) {
  if (!history.collection) return null;
  return (
    <>
      <p>
        {history.payment_year_groups ? (
          "Lọc theo năm dự kiến thanh toán trong bộ nguồn đang xem."
        ) : (
          <>
            Các đợt thuộc năm lợi nhuận đang chọn, nhóm theo lịch trả công bố.
            Chưa phải toàn bộ cổ tức trả trong từng năm thanh toán; không cộng
            DPS khác cơ sở thành tiền thực nhận.
          </>
        )}
      </p>
      {history.payment_year_groups?.length === 0 ? (
        <p>Chưa có đợt có lịch trả trong năm đã chọn.</p>
      ) : history.payment_calendar ? (
        (history.payment_year_groups ?? history.payment_calendar.groups).map(
          (group) => (
            <section key={group.payment_year ?? "unknown"}>
              <h3>
                {group.payment_year === null
                  ? "Chưa xác định năm thanh toán"
                  : `Lịch thanh toán năm ${group.payment_year}`}
              </h3>
              <PaymentRows
                rows={group.items}
                collectionId={history.collection!.id}
              />
            </section>
          ),
        )
      ) : (
        <p>Chưa có lịch nhóm theo năm thanh toán từ máy chủ.</p>
      )}
    </>
  );
}

function PaymentRows({
  rows,
  collectionId,
}: {
  rows: NonNullable<DividendHistoryResult["payment_timeline"]>;
  collectionId: number;
}) {
  return (
    <div className="analysis-table-scroll">
      <table className="analysis-table">
        <thead>
          <tr>
            <th>Năm lợi nhuận</th>
            <th>Tiền mặt (đồng/cp)</th>
            <th>Ngày GDKHQ</th>
            <th>Ngày ĐKCC</th>
            <th>Thanh toán dự kiến</th>
            <th>Số ngày từ ĐKCC</th>
            <th>Dời so với lịch đầu (ngày)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={`${row.notice_id}-${row.profit_year}-${i}`}>
              <th>{row.profit_year}</th>
              <td>
                <a
                  href={apiUrl(
                    `/dividend-collections/${collectionId}/sources/${row.source.sha256}`,
                  )}
                  target="_blank"
                  rel="noreferrer"
                  title="Đối chiếu thông báo nguồn"
                >
                  {money(row.dps_vnd)}
                </a>
              </td>
              <td>
                {row.ex_date || (
                  <abbr title="Chưa có ngày giao dịch không hưởng quyền từ nguồn">
                    —
                  </abbr>
                )}
              </td>
              <td>{row.record_date || "—"}</td>
              <td>
                {row.scheduled_payment_date || (
                  <abbr
                    title={
                      dividendReasons[row.schedule_reason || ""] ||
                      "Chưa có lịch thanh toán đủ căn cứ"
                    }
                  >
                    —
                  </abbr>
                )}
              </td>
              <td>{row.record_to_payment_days ?? "—"}</td>
              <td>{row.schedule_shift_days ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
