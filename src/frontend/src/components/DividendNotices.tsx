import { apiUrl } from "../api";
import { money, safeLink } from "../formatting";
import { dividendReasons, type DividendNotice } from "../dividends";

export function DividendNotices({
  notices,
  collectionId,
}: {
  notices: DividendNotice[];
  collectionId: number;
}) {
  return (
    <div className="dividend-notices">
      {" "}
      {notices.map((n) => (
        <details key={n.notice_id}>
          <summary>
            {n.published_date} · {n.title}
          </summary>
          <p>
            Đăng ký cuối cùng: {n.record_date || "Chưa có"} · Thanh toán dự
            kiến: {n.scheduled_payment_date || "Chưa có"} · Ngày không hưởng
            quyền: {n.ex_date || "Chưa có nguồn xác nhận"}.
          </p>
          {n.ex_date_source?.provider === "cafef" && (
            <p className="support-text">
              Ngày không hưởng quyền bổ sung từ CafeF, đối chiếu theo loại
              quyền, tỷ lệ và khoảng ngày công bố–đăng ký cuối cùng.{" "}
              <a
                href={apiUrl(
                  `/dividend-collections/${collectionId}/sources/${n.ex_date_source.sha256}`,
                )}
                target="_blank"
                rel="noreferrer"
              >
                Xem bản nguồn CafeF đã lưu
              </a>
              . Ngày này không phải ngày thanh toán; nguồn bổ sung cần được đối
              chiếu khi duyệt.
            </p>
          )}
          {n.components.map((c, i) => (
            <p key={i}>
              Năm lợi nhuận {c.profit_year}: {money(c.dps_vnd)} đồng/cổ phiếu
              {c.final ? " · Cổ tức còn lại theo thông báo" : ""}
              {c.calculation && (
                <small className="support-text">
                  {" "}
                  · Tự tính: {c.calculation.inputs.cash_percent}% × mệnh giá{" "}
                  {money(c.calculation.inputs.par_value_vnd)} đồng theo thông
                  báo.
                </small>
              )}
            </p>
          ))}
          {(n.registration_date || n.credit_date || n.trading_date) && (
            <p>
              {n.registration_date && (
                <>Đăng ký bổ sung: {n.registration_date}. </>
              )}
              {n.credit_date && <>Hạch toán: {n.credit_date}. </>}
              {n.trading_date && <>Giao dịch chính thức: {n.trading_date}. </>}
            </p>
          )}
          {n.share_ratio && (
            <p>
              {n.share_ratio.raw} · hệ số lý thuyết {n.share_ratio.factor}
            </p>
          )}
          {n.share_change && (
            <p>
              {n.share_change.additional_shares && (
                <>
                  Số cổ phiếu tăng đăng ký:{" "}
                  {money(n.share_change.additional_shares)}.{" "}
                </>
              )}
              {n.share_change.registered_shares_after && (
                <>
                  Số cổ phiếu đăng ký sau thay đổi:{" "}
                  {money(n.share_change.registered_shares_after)}.{" "}
                </>
              )}
              {n.share_change.subscription_ratio && (
                <>
                  Quyền mua: {n.share_change.subscription_ratio.old_shares} cổ
                  phiếu được mua{" "}
                  {n.share_change.subscription_ratio.offered_shares} cổ
                  phiếu.{" "}
                </>
              )}
              {n.share_change.issue_price_vnd && (
                <>
                  Giá phát hành: {money(n.share_change.issue_price_vnd)} đồng/cổ
                  phiếu.{" "}
                </>
              )}
              {["subscription", "employee_issue", "conversion"].includes(
                n.share_change.nature,
              ) &&
                n.share_effect?.kind !== "trading_status_change" && (
                  <>
                    Cần đối chiếu điều khoản phát hành và cơ sở EPS; không dùng
                    hệ số cổ phiếu miễn phí.
                  </>
                )}
            </p>
          )}
          {n.share_effect?.kind === "trading_status_change" && (
            <p title={n.share_effect.evidence.join("; ")}>
              Thông báo chuyển trạng thái giao dịch của cổ phiếu hạn chế chuyển
              nhượng; ngày này không được dùng làm ngày phát hành hoặc một lần
              tăng cổ phiếu mới. Đợt phát hành gốc vẫn cần được đối chiếu riêng.
            </p>
          )}
          {n.effective_status === "metadata_change_verified" && (
            <p>
              Đã đối chiếu: chỉ thay giấy tờ định danh, không đổi số tiền hoặc
              ngày quyền.
            </p>
          )}
          {n.payment_schedule_amendments?.length ? (
            <p>
              Lịch trả đã cập nhật theo thông báo{" "}
              {n.payment_schedule_amendments.join(", ")}; lịch gốc:{" "}
              {n.original_scheduled_payment_date || "Chưa có"}. Đây là lịch
              thông báo, chưa xác nhận thực trả.
            </p>
          ) : null}
          {n.effective_status === "payment_change_verified" && (
            <p>
              Đã đối chiếu: chỉ thay lịch thanh toán, không thay số tiền hoặc
              ngày quyền.
            </p>
          )}
          {n.revision_notice_ids?.length ? (
            <p>
              Số liệu hiệu lực đã đối chiếu qua thông báo{" "}
              {n.revision_notice_ids.join(", ")}.
              {n.original_values?.total_dps_vnd && (
                <>
                  {" "}
                  DPS đợt gốc: {money(n.original_values.total_dps_vnd)} đồng/cổ
                  phiếu.
                </>
              )}
              {n.original_values?.record_date && (
                <> Ngày đăng ký gốc: {n.original_values.record_date}.</>
              )}{" "}
              Bản gốc và từng thông báo sửa được giữ để truy vết.
            </p>
          ) : null}
          {n.effective_status === "revision_verified" && (
            <p>
              Đã ghép đoạn trước/sau với bản gốc và trích lại số liệu. Việc đối
              chiếu này chưa thay quyết định duyệt cả năm.
            </p>
          )}
          {(n.effective_reasons || n.reasons).map((r) => (
            <p key={r}>{dividendReasons[r] || r}</p>
          ))}
          {safeLink(n.source.url) && (
            <a
              className="button"
              href={safeLink(n.source.url)}
              target="_blank"
              rel="noreferrer"
            >
              Thông báo VSDC
            </a>
          )}{" "}
          <a
            className="button"
            href={apiUrl(
              `/dividend-collections/${collectionId}/sources/${n.source.sha256}`,
            )}
            target="_blank"
            rel="noreferrer"
          >
            Nguồn đã lưu
          </a>
          <details>
            <summary>Đọc nội dung đã trích và hash nguồn</summary>
            <p>
              <code>{n.source.sha256}</code>
            </p>
            <pre className="dividend-source-text">{n.source_text}</pre>
          </details>
        </details>
      ))}
    </div>
  );
}
