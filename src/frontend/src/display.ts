// Khóa bảng khác nhau theo nguồn: PDF dùng KQKD/LCTT-*, bảng SSC RDP dùng BCKQKD/BCLCTT_*.
const tableNames: Record<string, string> = {
  BCDKT: "Cân đối kế toán",
  KQKD: "Kết quả kinh doanh",
  BCKQKD: "Kết quả kinh doanh",
  "LCTT-GT": "Lưu chuyển tiền tệ · gián tiếp",
  "LCTT-TT": "Lưu chuyển tiền tệ · trực tiếp",
  BCLCTT_GT: "Lưu chuyển tiền tệ · gián tiếp",
  BCLCTT_TT: "Lưu chuyển tiền tệ · trực tiếp",
};
export const tableName = (key: string) =>
  key.startsWith("EPS-NOTE-")
    ? `Thuyết minh EPS · trang ${key.slice(9)}`
    : tableNames[key] || key;
export const date = (value: unknown) => {
  if (typeof value !== "string" || !value.trim()) return "Chưa ghi nhận";
  // Ngày công bố có thể là chữ tiếng Việt; giữ đúng dữ liệu đã ghi, không đoán thứ tự tháng/ngày.
  if (!/^\d{4}-\d{2}-\d{2}(T|$)/.test(value)) return value;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : parsed.toLocaleString("vi-VN");
};
