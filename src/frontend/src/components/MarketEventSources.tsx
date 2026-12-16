import { apiUrl } from "../api";
import type { MarketEventSupplement } from "../dividends";

export function MarketEventSources({
  supplement,
  collectionId,
}: {
  supplement?: MarketEventSupplement | null;
  collectionId: number;
}) {
  if (!supplement || supplement.status === "not_needed") return null;
  return (
    <div className="notice market-event-sources">
      <p>
        Nguồn CafeF lịch sử cho ngày giao dịch không hưởng quyền:{" "}
        {supplement.linked_notice_ids.length} thông báo ghép khớp,{" "}
        {supplement.unresolved_notice_ids.length} chưa ghép duy nhất,{" "}
        {supplement.conflicts.length} chênh lệch với ngày nguồn chính thức. Bổ
        sung nguồn không tự xác nhận đủ cổ tức năm hoặc cấp quyết định duyệt.
      </p>
      {supplement.source && (
        <p>
          <a
            href={apiUrl(
              `/dividend-collections/${collectionId}/sources/${supplement.source.sha256}`,
            )}
            target="_blank"
            rel="noreferrer"
          >
            Đọc bản nguồn CafeF đã lưu
          </a>{" "}
          · Thu lúc {supplement.source.retrieved_at}.
        </p>
      )}
      {supplement.status === "not_configured" && (
        <p>
          Chưa cấu hình nguồn CafeF. Ngày GDKHQ được để trống, không lấy từ
          nguồn khác thay thế.
        </p>
      )}
      {supplement.status === "incomplete" && (
        <p>
          Chưa thu được đầy đủ nguồn CafeF. Dữ liệu chính thức vẫn được giữ,
          ngày còn thiếu chưa được điền.
        </p>
      )}
      {supplement.status === "primary_incomplete" && (
        <p>
          Chưa đọc đủ các đợt quyền VSDC để ghép ngày CafeF. Ngày GDKHQ được để
          trống cho đến khi ghép được duy nhất.
        </p>
      )}

      {!!supplement.events?.length && (
        <details>
          <summary>
            Lịch sử quyền CafeF đã thu trong phạm vi ({supplement.events.length}{" "}
            dòng)
          </summary>
          <p>
            Đây là các dòng quan sát từ nguồn, chưa là tổng DPS theo năm lợi
            nhuận. Muốn quy tỷ lệ tiền mặt thành đồng/cổ phiếu cần mệnh giá có
            nguồn; năm lợi nhuận, lịch thanh toán và độ đầy đủ năm vẫn cần đối
            chiếu.
          </p>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Ngày nguồn</th>
                  <th>Loại ngày</th>
                  <th>Nội dung gốc CafeF</th>
                </tr>
              </thead>
              <tbody>
                {supplement.events.map((event, index) => (
                  <tr key={`${event.event_id}:${index}`}>
                    <td>{event.date}</td>
                    <td>
                      {event.date_kind === "ex_date"
                        ? "Ngày không hưởng quyền"
                        : event.date_kind === "issue_date"
                          ? "Ngày phát hành"
                          : "Chưa xác định loại ngày"}
                    </td>
                    <td>{event.source_text}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
      {supplement.conflicts.map((item) => (
        <p key={item.notice_id}>
          Thông báo {item.notice_id}: nguồn chính thức {item.official_date},
          CafeF {item.cafef_date}. Cần đối chiếu mâu thuẫn trước khi sử dụng.
        </p>
      ))}
    </div>
  );
}
