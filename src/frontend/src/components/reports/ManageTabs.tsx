export type ManageTab =
  "reports" | "collect" | "review" | "issues" | "industry";

const TABS: readonly (readonly [ManageTab, string])[] = [
  ["reports", "Báo cáo"],
  ["collect", "Thu thập & chuẩn hóa"],
  ["issues", "Lỗi & đối chiếu"],
  ["review", "Duyệt dữ liệu"],
  ["industry", "Nhóm ngành"],
];

/** Thanh chức năng của trang quản lý dữ liệu; việc xác nhận bỏ thay đổi do trang cha quyết định. */
export function ManageTabs({
  active,
  onSelect,
}: {
  active: ManageTab;
  onSelect: (tab: ManageTab) => void;
}) {
  return (
    <div
      className="function-tabs"
      role="tablist"
      aria-label="Chức năng quản lý dữ liệu"
    >
      {TABS.map(([key, label]) => (
        <button
          key={key}
          role="tab"
          aria-selected={active === key}
          onClick={() => onSelect(key)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}
