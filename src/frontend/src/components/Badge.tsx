import type { ReactNode } from "react";
export function Badge({
  missing = false,
  status,
  children,
}: {
  missing?: boolean;
  status?: string;
  children?: ReactNode;
}) {
  const approved = status === "approved",
    rejected = status === "rejected";
  return (
    <span
      className={`badge ${approved ? "approved" : rejected ? "rejected" : missing ? "muted" : ""}`}
    >
      <span />
      {children ||
        (approved
          ? "Đã duyệt"
          : rejected
            ? "Từ chối"
            : missing
              ? "Thiếu / chưa rõ"
              : "Chờ duyệt")}
    </span>
  );
}
