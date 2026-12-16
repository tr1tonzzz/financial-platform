import { useEffect, useId, useRef, useState, type CSSProperties } from "react";

import { money } from "../formatting";

type ActivePoint = { series: number; index: number; context: string };
/** Đơn vị → [nhãn sau giá trị, nhãn trục]; "index" là chỉ số năm gốc = 100 (TrendSection). */
const UNIT_LABELS: Record<string, [string, string]> = {
  VND: ["đồng", "Tỷ đồng"],
  percent: ["%", "%"],
  "VND/share": ["đồng/cổ phiếu", "Đồng/cổ phiếu"],
  index: ["điểm", "Chỉ số, năm gốc = 100"],
};
const plottable = (value: string | null): value is string =>
  value !== null && value.trim() !== "" && Number.isFinite(Number(value));
const colors = [
  "var(--series-1)",
  "var(--series-2)",
  "var(--series-3)",
  "var(--series-4)",
  "var(--series-5)",
];
export function FinancialChart({
  years,
  series,
  unit,
  onPoint,
  metricLabel,
}: {
  years: number[];
  series: { name: string; values: (string | null)[] }[];
  unit: string;
  metricLabel?: string;
  onPoint: (seriesIndex: number, yearIndex: number) => void;
}) {
  const tooltipId = useId();
  const viewport = useRef<HTMLDivElement>(null);
  const [availableWidth, setAvailableWidth] = useState(840);
  const hasData = series.some((item) => item.values.some(plottable));
  useEffect(() => {
    if (!viewport.current) return;
    // Đổi hệ tọa độ SVG theo vùng hiển thị để chữ không bị thu nhỏ trên điện thoại.
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width > 0)
        setAvailableWidth(Math.round(entry.contentRect.width));
    });
    observer.observe(viewport.current);
    return () => observer.disconnect();
  }, [hasData]);
  const chartWidth = Math.max(
    240,
    Math.min(1100, availableWidth),
    years.length > 5 ? 76 + years.length * 72 : 0,
    years.length === 1 && series.length > 3 ? 104 + series.length * 52 : 0,
  );
  const plotSpan = chartWidth - 104;
  const [hovered, setHovered] = useState<ActivePoint | null>(null);
  const [focused, setFocused] = useState<ActivePoint | null>(null);
  // Chuỗi được làm nổi khi trỏ vào chú giải; các chuỗi khác lùi về làm bối cảnh.
  const [legendSeries, setLegendSeries] = useState<number | null>(null);
  // Không để tooltip của chỉ tiêu/kỳ cũ xuất hiện khi dữ liệu đổi trong cùng biểu đồ.
  const context = JSON.stringify([years, series, unit, metricLabel]);
  const active =
    [hovered, focused].find((point) => point?.context === context) ?? null;
  const [unitLabel, axisLabel] = UNIT_LABELS[unit] ?? ["lần", "Lần"];
  // Chỉ đổi sang Number cho tọa độ SVG; bảng và JSON vẫn giữ số Decimal chính xác.
  const divisor = unit === "VND" ? 1e9 : 1;
  const values = series.flatMap((s) =>
    s.values.filter(plottable).map((v) => Number(v) / divisor),
  );
  if (!values.length)
    return (
      <p className="support-text">
        Chưa có điểm dữ liệu đủ điều kiện để vẽ biểu đồ.
      </p>
    );
  // Cột và số tiền tính từ 0. Đường chỉ số tính quanh gốc 100 và nới ít nhất ±5 điểm,
  // nếu trục bắt đầu từ 0 thì mức thay đổi vài phần trăm trông như đường phẳng.
  const origin = unit === "index" ? 100 : 0;
  const pad = unit === "index" ? 5 : 0;
  const lo = Math.min(origin - pad, ...values),
    hi = Math.max(origin + pad, ...values),
    span = hi - lo || 1;
  const x = (i: number) =>
    years.length === 1
      ? chartWidth / 2
      : 76 + (i * plotSpan) / (years.length - 1);
  const y = (v: string) => 220 - ((Number(v) / divisor - lo) / span) * 180;
  const barX = (si: number) => 76 + ((si + 0.15) * plotSpan) / series.length;
  const barWidth = Math.min(100, (plotSpan / series.length) * 0.65);
  const pointX = (si: number, i: number) =>
    years.length === 1 ? barX(si) + barWidth / 2 : x(i);
  const activeSeries = active ? series[active.series] : null;
  const activeValue =
    active && activeSeries ? activeSeries.values[active.index] : null;
  const activeX = active ? pointX(active.series, active.index) : 0;
  const activeY = activeValue !== null ? y(activeValue) : 0;
  const emphasised = active?.series ?? legendSeries;
  const alignment =
    activeX < chartWidth * 0.3
      ? "start"
      : activeX > chartWidth * 0.7
        ? "end"
        : "center";
  const formatted = (value: string) =>
    unit === "VND"
      ? money(value)
      : Number(value).toLocaleString("vi-VN", {
          maximumFractionDigits: 6,
        });
  return (
    <figure className="financial-chart">
      <figcaption>
        {axisLabel} · Chọn điểm/cột để truy xuất nguồn. Tab để xem giá trị. Kỳ
        thiếu không nối đường.
      </figcaption>
      <div
        ref={viewport}
        className="financial-chart-scroll"
        tabIndex={0}
        role="region"
        aria-label={
          chartWidth > availableWidth + 1
            ? "Biểu đồ tài chính, cuộn ngang để xem các kỳ"
            : "Biểu đồ tài chính"
        }
      >
        <div
          className="financial-chart-plot"
          style={{ width: chartWidth, minWidth: chartWidth }}
        >
          <svg
            viewBox={`0 0 ${chartWidth} 275`}
            style={{ height: 275 }}
            role="group"
            aria-label={`Xu hướng ${years.join(", ")}; đơn vị ${axisLabel.toLowerCase()}`}
          >
            {[0, 0.25, 0.5, 0.75, 1].map((f) => (
              <g key={f}>
                <line
                  x1="76"
                  x2={chartWidth - 24}
                  y1={220 - f * 180}
                  y2={220 - f * 180}
                  stroke="var(--line)"
                  strokeDasharray={f === 0 ? undefined : "3 5"}
                />
                <text x="68" y={224 - f * 180} textAnchor="end">
                  {(lo + f * span).toLocaleString("vi-VN", {
                    maximumFractionDigits: 2,
                  })}
                </text>
              </g>
            ))}
            {years.map((year, i) => (
              <text key={year} x={x(i)} y="248" textAnchor="middle">
                {year}
              </text>
            ))}
            {active && years.length > 1 && (
              <line
                className="chart-crosshair"
                x1={activeX}
                x2={activeX}
                y1="30"
                y2="220"
                pointerEvents="none"
              />
            )}
            {series.map((s, si) => (
              <g
                key={s.name}
                stroke={colors[si % colors.length]}
                className={
                  emphasised !== null && emphasised !== si
                    ? "chart-series chart-series-context"
                    : "chart-series"
                }
              >
                {s.values.map((v, i) => {
                  if (!plottable(v)) return null;
                  const label = `${metricLabel ? metricLabel + " · " : ""}${s.name} · ${years[i]}: ${formatted(v)} ${unitLabel}`;
                  const selected = active?.series === si && active.index === i;
                  const point = { series: si, index: i, context };
                  return (
                    <g
                      key={i}
                      role="button"
                      tabIndex={0}
                      aria-label={label}
                      aria-describedby={selected ? tooltipId : undefined}
                      onPointerEnter={() => setHovered(point)}
                      onPointerLeave={() => setHovered(null)}
                      onFocus={() => setFocused(point)}
                      onBlur={() => setFocused(null)}
                      style={{ cursor: "pointer" }}
                      onClick={() => onPoint(si, i)}
                      onKeyDown={(e) => {
                        if (e.key === "Escape") {
                          setHovered(null);
                          setFocused(null);
                        }
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          onPoint(si, i);
                        }
                      }}
                    >
                      {years.length === 1 ? (
                        <rect
                          x={barX(si)}
                          y={Math.min(y(v), y("0"))}
                          width={barWidth}
                          height={Math.max(2, Math.abs(y(v) - y("0")))}
                          fill={colors[si % colors.length]}
                        />
                      ) : (
                        <>
                          {i > 0 && plottable(s.values[i - 1]) && (
                            <line
                              x1={x(i - 1)}
                              x2={x(i)}
                              y1={y(s.values[i - 1]!)}
                              y2={y(v)}
                              strokeWidth="2.5"
                              pointerEvents="none"
                            />
                          )}
                          <circle
                            cx={x(i)}
                            cy={y(v)}
                            r="13"
                            fill="transparent"
                            stroke="none"
                          />
                          <circle
                            className="chart-point"
                            pointerEvents="none"
                            cx={x(i)}
                            cy={y(v)}
                            r={selected ? 7 : 5}
                            fill={colors[si % colors.length]}
                          />
                        </>
                      )}
                    </g>
                  );
                })}
              </g>
            ))}
          </svg>
          {active && activeSeries && activeValue !== null && (
            <div
              id={tooltipId}
              role="tooltip"
              className={`financial-chart-tooltip source-lens tooltip-${alignment}${chartWidth < 480 ? " tooltip-inline" : activeY < 120 ? " tooltip-below" : ""}`}
              style={
                {
                  left: `${(activeX / chartWidth) * 100}%`,
                  top: `${(activeY / 275) * 100}%`,
                  "--point-color": colors[active.series % colors.length],
                } as CSSProperties
              }
            >
              <strong className="chart-tooltip-title">
                Năm {years[active.index]} - {metricLabel || activeSeries.name}
              </strong>
              {metricLabel && (
                <span className="chart-tooltip-series">
                  {activeSeries.name}
                </span>
              )}
              <span className="chart-tooltip-value">
                {formatted(activeValue)} {unitLabel}
              </span>
              <span className="chart-tooltip-hint">
                Bấm hoặc Enter để mở bản dữ liệu nguồn
              </span>
            </div>
          )}
        </div>
      </div>
      <div className="chart-legend">
        {series.map((s, i) => (
          <span
            key={s.name}
            onPointerEnter={() => setLegendSeries(i)}
            onPointerLeave={() => setLegendSeries(null)}
          >
            <i style={{ background: colors[i % colors.length] }} />
            {s.name}
          </span>
        ))}
      </div>
    </figure>
  );
}
