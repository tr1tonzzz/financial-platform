export function statementLabel(label: string): string {
  return label.replace(
    /\s*[({](?=[\d\s=+\-−*/().{}]*=)[\d\s=+\-−*/().{}]+[)}]\s*$/u,
    "",
  );
}

export function money(
  value: string | null,
  unit: "VND" | "billion" = "VND",
): string {
  if (value === null) return "—";
  if (!/^-?\d+$/.test(value)) return value;
  const amount = BigInt(value);
  if (unit === "VND") return amount.toLocaleString("vi-VN");
  // Tính bằng số nguyên, không chuyển giá trị tài chính qua kiểu Number của JavaScript.
  const absolute = amount < 0n ? -amount : amount;
  const rounded = (absolute + 500000n) / 1000000n;
  const whole = rounded / 1000n;
  // Luôn giữ ba chữ số thập phân để các số trong cùng cột thẳng hàng theo dấu phẩy.
  const fraction = (rounded % 1000n).toString().padStart(3, "0");
  return `${amount < 0n ? "−" : ""}${whole.toLocaleString("vi-VN")},${fraction}`;
}
/** Giá nhập tay theo đồng: "61.500" hoặc "61 500" → "61500"; null khi không phải số nguyên dương. */
export function vndInput(text: string): string | null {
  const digits = text.replace(/[.\s\u00a0]/g, "");
  return /^[1-9]\d{0,11}$/.test(digits) ? digits : null;
}
/** Ngược với money(…, "billion"): "1.234,5" tỷ đồng → "1234500000000" đồng; sai định dạng trả null. */
export function billionToVnd(text: string): string | null {
  const match = /^(-?)(\d{1,3}(?:\.\d{3})*|\d+)(?:,(\d{1,9}))?$/.exec(
    text
      .trim()
      .replace(/[\s\u00a0]/g, "")
      .replace("−", "-"),
  );
  if (!match) return null;
  const [, sign, whole, fraction = ""] = match;
  const amount = BigInt(whole.replaceAll(".", "") + fraction.padEnd(9, "0"));
  return amount === 0n ? "0" : `${sign}${amount}`;
}
export const sourceName = (pipeline: string) =>
  pipeline.startsWith("rdp_")
    ? "SSC RDP (JSON)"
    : pipeline.startsWith("ssc_")
      ? "Bảng nguồn SSC"
      : "PDF · Paddle + VietOCR";
export function safeLink(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) ? url.href : undefined;
  } catch {
    return undefined;
  }
}
