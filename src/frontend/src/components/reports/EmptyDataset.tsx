/** Thông báo khi không có bản dữ liệu nào để hiển thị: kho trống hoặc bộ lọc không khớp. */
export function EmptyDataset({
  hasReports,
  showAction,
  onClearFilters,
  onManage,
}: {
  hasReports: boolean;
  showAction: boolean;
  onClearFilters: () => void;
  onManage: () => void;
}) {
  return (
    <div className="panel empty">
      <h2>
        {hasReports ? "Không có bản dữ liệu phù hợp" : "Chưa có bộ dữ liệu"}
      </h2>
      <p>
        {hasReports
          ? "Thay đổi doanh nghiệp hoặc năm báo cáo; hệ thống giữ năm đã chọn và không tự lấy số của năm khác."
          : "Thu thập và kiểm tra báo cáo trước khi khai thác."}
      </p>
      {showAction && (
        <button
          className="button"
          onClick={hasReports ? onClearFilters : onManage}
        >
          {hasReports ? "Bỏ bộ lọc" : "Đến quản lý dữ liệu"}
        </button>
      )}
    </div>
  );
}
