/** Cảnh báo khi người dùng mở lỗi của bản khác trong lúc phần đối chiếu hiện tại chưa lưu. */
export function PendingIssueNotice({
  onContinue,
  onDiscard,
}: {
  onContinue: () => void;
  onDiscard: () => void;
}) {
  return (
    <div role="alert" className="notice issue-pending">
      <p>
        Phần đối chiếu hiện tại có nội dung chưa lưu. Tiếp tục xử lý hoặc bỏ đề
        xuất trước khi mở bản dữ liệu khác.
      </p>
      <button className="button" onClick={onContinue}>
        Tiếp tục đối chiếu hiện tại
      </button>
      <button className="button" onClick={onDiscard}>
        Bỏ đề xuất và mở bản khác
      </button>
    </div>
  );
}
