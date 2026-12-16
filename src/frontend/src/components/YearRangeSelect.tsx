/** Cùng cách chọn giai đoạn cho phân tích tài chính và cổ tức. */
export function YearRangeSelect({
  years,
  start,
  end,
  onChange,
  labelPrefix = "",
  disabled = false,
}: {
  years: number[];
  start: string;
  end: string;
  onChange: (start: string, end: string) => void;
  labelPrefix?: string;
  disabled?: boolean;
}) {
  // Giữ khoảng năm người dùng đã chọn khi đổi doanh nghiệp; không tự xóa ý định phân tích.
  const choices = [
    ...new Set([
      ...years,
      ...[start, end].filter(Boolean).map(Number).filter(Number.isInteger),
    ]),
  ].sort((a, b) => a - b);
  return (
    <>
      <label>
        Từ năm
        <select
          aria-label={labelPrefix ? `${labelPrefix} từ năm` : "Từ năm"}
          value={start}
          disabled={disabled}
          onChange={(e) =>
            onChange(
              e.target.value,
              e.target.value
                ? end || String(years.at(-1) ?? e.target.value)
                : "",
            )
          }
        >
          <option value="">Toàn bộ giai đoạn</option>
          {choices.map((year) => (
            <option key={year} value={year}>
              {year}
              {!years.includes(year) && " · đã chọn trước đó"}
            </option>
          ))}
        </select>
      </label>
      <label>
        Đến năm
        <select
          aria-label={labelPrefix ? `${labelPrefix} đến năm` : "Đến năm"}
          value={end}
          disabled={disabled}
          onChange={(e) =>
            onChange(
              e.target.value ? start || String(years[0] ?? e.target.value) : "",
              e.target.value,
            )
          }
        >
          <option value="">Toàn bộ giai đoạn</option>
          {choices.map((year) => (
            <option key={year} value={year}>
              {year}
              {!years.includes(year) && " · đã chọn trước đó"}
            </option>
          ))}
        </select>
      </label>
    </>
  );
}
