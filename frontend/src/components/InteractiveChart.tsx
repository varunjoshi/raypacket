import React, { useEffect, useId, useMemo, useRef, useState } from "react";

export interface ChartSeriesConfig {
  key: string;
  label: string;
  color: string;
}

interface InteractiveChartProps {
  data: Record<string, string | number>[];
  categoryKey: string;
  series: ChartSeriesConfig[];
  type: "area" | "line" | "bar";
  height?: number;
  yAxisLabel?: string;
  xAxisLabel?: string;
  unit?: string;
  smooth?: boolean;
}

function niceScale(maxVal: number, tickCount = 4): { max: number; ticks: number[] } {
  if (!Number.isFinite(maxVal) || maxVal <= 0) {
    return { max: 100, ticks: [0, 25, 50, 75, 100] };
  }
  const rawStep = maxVal / tickCount;
  const pow10 = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const norm = rawStep / pow10;
  let step: number;
  if (norm <= 1) step = 1 * pow10;
  else if (norm <= 2) step = 2 * pow10;
  else if (norm <= 2.5) step = 2.5 * pow10;
  else if (norm <= 5) step = 5 * pow10;
  else step = 10 * pow10;

  const niceMax = Math.ceil(maxVal / step) * step;
  const ticks: number[] = [];
  for (let v = 0; v <= niceMax + step * 0.001; v += step) {
    ticks.push(Number(v.toFixed(6)));
  }
  return { max: niceMax, ticks };
}

function formatAxisNum(v: number): string {
  if (Math.abs(v) >= 10000) return `${(v / 1000).toFixed(1)}k`;
  if (Math.abs(v) >= 1000) return Math.round(v).toLocaleString();
  if (Number.isInteger(v)) return String(v);
  return v.toFixed(1);
}

function formatTooltipNum(v: number, unit?: string): string {
  const numStr = Number.isInteger(v)
    ? v.toLocaleString()
    : Math.abs(v) >= 100
      ? v.toFixed(1)
      : v.toFixed(2);
  return unit ? `${numStr} ${unit}` : numStr;
}

/** Monotone cubic Hermite spline path so curves stay smooth without overshooting below zero. */
function buildMonotonePath(pts: { x: number; y: number }[], baselineY: number): string {
  const n = pts.length;
  if (n === 0) return "";
  if (n === 1) return `M ${pts[0].x.toFixed(2)} ${pts[0].y.toFixed(2)}`;
  if (n === 2) {
    return `M ${pts[0].x.toFixed(2)} ${pts[0].y.toFixed(2)} L ${pts[1].x.toFixed(2)} ${pts[1].y.toFixed(2)}`;
  }

  const dx: number[] = [];
  const dy: number[] = [];
  const slopes: number[] = [];
  for (let i = 0; i < n - 1; i++) {
    const dxi = pts[i + 1].x - pts[i].x || 1e-6;
    const dyi = pts[i + 1].y - pts[i].y;
    dx.push(dxi);
    dy.push(dyi);
    slopes.push(dyi / dxi);
  }

  const tangents: number[] = new Array(n).fill(0);
  tangents[0] = slopes[0];
  tangents[n - 1] = slopes[n - 2];
  for (let i = 1; i < n - 1; i++) {
    if (slopes[i - 1] * slopes[i] <= 0) {
      tangents[i] = 0;
    } else {
      tangents[i] = (slopes[i - 1] + slopes[i]) / 2;
    }
  }

  // Fritsch-Carlson clamping to prevent overshoot
  for (let i = 0; i < n - 1; i++) {
    if (Math.abs(slopes[i]) < 1e-9) {
      tangents[i] = 0;
      tangents[i + 1] = 0;
    } else {
      const a = tangents[i] / slopes[i];
      const b = tangents[i + 1] / slopes[i];
      const s = a * a + b * b;
      if (s > 9) {
        const tau = 3 / Math.sqrt(s);
        tangents[i] = tau * a * slopes[i];
        tangents[i + 1] = tau * b * slopes[i];
      }
    }
  }

  const parts: string[] = [`M ${pts[0].x.toFixed(2)} ${pts[0].y.toFixed(2)}`];
  for (let i = 0; i < n - 1; i++) {
    const h = dx[i] / 3;
    const cp1x = pts[i].x + h;
    const cp1y = Math.min(baselineY, pts[i].y + tangents[i] * h);
    const cp2x = pts[i + 1].x - h;
    const cp2y = Math.min(baselineY, pts[i + 1].y - tangents[i + 1] * h);
    parts.push(
      `C ${cp1x.toFixed(2)} ${cp1y.toFixed(2)}, ${cp2x.toFixed(2)} ${cp2y.toFixed(2)}, ${pts[i + 1].x.toFixed(2)} ${pts[i + 1].y.toFixed(2)}`
    );
  }
  return parts.join(" ");
}

function buildLinearPath(pts: { x: number; y: number }[]): string {
  if (!pts.length) return "";
  return pts
    .map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(2)} ${p.y.toFixed(2)}`)
    .join(" ");
}

export const InteractiveChart: React.FC<InteractiveChartProps> = ({
  data,
  categoryKey,
  series,
  type,
  height = 260,
  yAxisLabel,
  xAxisLabel,
  unit,
  smooth = true,
}) => {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [width, setWidth] = useState(720);
  const [hiddenKeys, setHiddenKeys] = useState<Record<string, boolean>>({});
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const [cursorY, setCursorY] = useState<number>(40);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const update = () => {
      const nextW = Math.max(260, Math.floor(el.getBoundingClientRect().width));
      setWidth((prev) => (prev === nextW ? prev : nextW));
    };
    update();
    if (typeof ResizeObserver !== "undefined") {
      const ro = new ResizeObserver(update);
      ro.observe(el);
      return () => ro.disconnect();
    }
    window.addEventListener("resize", update);
    return () => window.removeEventListener("resize", update);
  }, []);

  // Reset hover if dataset shrinks beneath active index
  useEffect(() => {
    if (hoverIdx !== null && hoverIdx >= data.length) {
      setHoverIdx(null);
    }
  }, [data.length, hoverIdx]);

  const visibleSeries = useMemo(
    () => series.filter((s) => !hiddenKeys[s.key]),
    [series, hiddenKeys]
  );

  const margin = { top: 14, right: 16, bottom: xAxisLabel ? 42 : 28, left: 52 };
  const plotW = Math.max(80, width - margin.left - margin.right);
  const plotH = Math.max(100, height - margin.top - margin.bottom);

  const { yMin, yMax, yTicks } = useMemo(() => {
    let maxV = 0;
    let minV = Infinity;
    for (const row of data) {
      for (const s of visibleSeries) {
        const val = Number(row[s.key]);
        if (Number.isFinite(val)) {
          if (val > maxV) maxV = val;
          if (val < minV) minV = val;
        }
      }
    }
    if (type === "line" && Number.isFinite(minV) && minV > 50 && maxV - minV < maxV * 0.35) {
      // Narrow-band signals like grid voltage (e.g. 225-238V): auto-zoom Y-axis cleanly
      const pad = Math.max(2, (maxV - minV) * 0.25);
      const lo = Math.floor((minV - pad) / 2) * 2;
      const hi = Math.ceil((maxV + pad) / 2) * 2;
      const step = (hi - lo) / 4;
      const ticks = [0, 1, 2, 3, 4].map((i) => Number((lo + step * i).toFixed(1)));
      return { yMin: lo, yMax: hi, yTicks: ticks };
    }
    const nice = niceScale(maxV, 4);
    return { yMin: 0, yMax: nice.max, yTicks: nice.ticks };
  }, [data, visibleSeries, type]);

  const ySpan = Math.max(1e-6, yMax - yMin);
  const yToPx = (val: number) => margin.top + plotH - ((val - yMin) / ySpan) * plotH;

  const n = data.length;
  const xForIndex = (idx: number): number => {
    if (type === "bar") {
      const bandW = plotW / Math.max(1, n);
      return margin.left + bandW * (idx + 0.5);
    }
    if (n <= 1) return margin.left + plotW / 2;
    return margin.left + (idx / (n - 1)) * plotW;
  };

  // Compute crisp X tick indices without overlapping labels
  const xTickIndices = useMemo(() => {
    if (n === 0) return [];
    const maxTicks = Math.max(2, Math.min(n, Math.floor(plotW / 76)));
    if (n <= maxTicks) return Array.from({ length: n }, (_, i) => i);
    const step = Math.ceil((n - 1) / (maxTicks - 1));
    const out: number[] = [];
    for (let i = 0; i < n; i += step) out.push(i);
    const last = out[out.length - 1];
    if (last !== n - 1) {
      if (n - 1 - last < step * 0.65) {
        out[out.length - 1] = n - 1;
      } else {
        out.push(n - 1);
      }
    }
    return out;
  }, [n, plotW]);

  const baselineY = margin.top + plotH;

  const seriesPaths = useMemo(() => {
    if (type === "bar") return [];
    return visibleSeries.map((s) => {
      const pts = data.map((row, idx) => {
        const raw = Number(row[s.key]);
        const val = Number.isFinite(raw) ? raw : 0;
        return { x: xForIndex(idx), y: yToPx(val), val };
      });
      const linePath = smooth ? buildMonotonePath(pts, baselineY) : buildLinearPath(pts);
      const areaPath =
        type === "area" && pts.length >= 2
          ? `${linePath} L ${pts[pts.length - 1].x.toFixed(2)} ${baselineY.toFixed(2)} L ${pts[0].x.toFixed(2)} ${baselineY.toFixed(2)} Z`
          : "";
      return { ...s, pts, linePath, areaPath };
    });
  }, [data, visibleSeries, type, smooth, plotW, plotH, yMin, yMax]);

  const updatePointer = (clientX: number, clientY: number) => {
    if (!svgRef.current || n === 0) return;
    const rect = svgRef.current.getBoundingClientRect();
    const relX = clientX - rect.left;
    const relY = clientY - rect.top;
    const clampedX = Math.max(margin.left, Math.min(margin.left + plotW, relX));
    let idx: number;
    if (type === "bar") {
      const bandW = plotW / n;
      idx = Math.floor((clampedX - margin.left) / bandW);
    } else if (n === 1) {
      idx = 0;
    } else {
      idx = Math.round(((clampedX - margin.left) / plotW) * (n - 1));
    }
    idx = Math.max(0, Math.min(n - 1, idx));
    setHoverIdx(idx);
    setCursorY(Math.max(margin.top, Math.min(baselineY - 12, relY)));
  };

  const handlePointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    updatePointer(e.clientX, e.clientY);
  };

  const handlePointerLeave = () => {
    setHoverIdx(null);
  };

  const toggleSeries = (key: string) => {
    setHiddenKeys((prev) => {
      const next = { ...prev, [key]: !prev[key] };
      const anyVisible = series.some((s) => !next[s.key]);
      return anyVisible ? next : prev;
    });
  };

  const hoveredRow = hoverIdx !== null && hoverIdx < n ? data[hoverIdx] : null;
  const hoveredX = hoverIdx !== null && hoverIdx < n ? xForIndex(hoverIdx) : 0;
  const placeTooltipLeft = hoveredX > width * 0.62;
  const tooltipLeft = placeTooltipLeft
    ? Math.max(8, hoveredX - 188)
    : Math.min(width - 196, hoveredX + 14);
  const tooltipTop = Math.max(8, Math.min(height - 96, cursorY - 16));

  const rawUid = useId();
  const gradPrefix = useMemo(() => `rpgrad_${rawUid.replace(/[^a-zA-Z0-9_-]/g, "")}`, [rawUid]);

  const bandW = type === "bar" ? plotW / Math.max(1, n) : 0;
  const groupPad = Math.max(4, bandW * 0.18);
  const innerGroupW = Math.max(4, bandW - groupPad * 2);
  const barW = visibleSeries.length
    ? Math.max(2, Math.min(28, (innerGroupW - (visibleSeries.length - 1) * 2) / visibleSeries.length))
    : 8;
  const totalBarsW = visibleSeries.length * barW + Math.max(0, visibleSeries.length - 1) * 2;

  return (
    <div ref={wrapRef} className="hv-chart-root">
      {yAxisLabel && <div className="hv-chart-y-title">{yAxisLabel}</div>}

      <div className="hv-chart-stage" style={{ height }}>
        <svg
          ref={svgRef}
          width={width}
          height={height}
          className="hv-chart-svg"
          role="img"
          aria-label={yAxisLabel ? `${yAxisLabel} chart` : "Telemetry chart"}
          onPointerMove={handlePointerMove}
          onPointerDown={handlePointerMove}
          onPointerLeave={handlePointerLeave}
        >
          {type === "area" && (
            <defs>
              {seriesPaths.map((s, sIdx) => (
                <linearGradient key={s.key} id={`${gradPrefix}_${sIdx}`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={s.color} stopOpacity="0.22" />
                  <stop offset="100%" stopColor={s.color} stopOpacity="0.01" />
                </linearGradient>
              ))}
            </defs>
          )}

          {/* Horizontal Grid + Y Axis Ticks */}
          {yTicks.map((tick) => {
            const py = yToPx(tick);
            return (
              <g key={tick}>
                <line
                  x1={margin.left}
                  x2={margin.left + plotW}
                  y1={py}
                  y2={py}
                  className={tick === yMin ? "hv-chart-axis-line" : "hv-chart-grid-line"}
                />
                <text x={margin.left - 8} y={py + 4} textAnchor="end" className="hv-chart-tick">
                  {formatAxisNum(tick)}
                </text>
              </g>
            );
          })}

          {/* Bar Hover Band */}
          {type === "bar" && hoverIdx !== null && (
            <rect
              x={margin.left + hoverIdx * bandW}
              y={margin.top}
              width={bandW}
              height={plotH}
              className="hv-chart-hover-band"
            />
          )}

          {/* Area / Line Series */}
          {type !== "bar" &&
            seriesPaths.map((s, sIdx) => (
              <g key={s.key}>
                {type === "area" && s.areaPath && (
                  <path d={s.areaPath} fill={`url(#${gradPrefix}_${sIdx})`} stroke="none" />
                )}
                <path
                  d={s.linePath}
                  fill="none"
                  stroke={s.color}
                  strokeWidth={2}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </g>
            ))}

          {/* Grouped Bar Series */}
          {type === "bar" &&
            data.map((row, idx) => {
              const centerX = xForIndex(idx);
              const startX = centerX - totalBarsW / 2;
              return (
                <g key={idx}>
                  {visibleSeries.map((s, sIdx) => {
                    const raw = Number(row[s.key]);
                    const val = Number.isFinite(raw) ? Math.max(0, raw) : 0;
                    const py = yToPx(val);
                    const bh = Math.max(0, baselineY - py);
                    const bx = startX + sIdx * (barW + 2);
                    return (
                      <rect
                        key={s.key}
                        x={bx}
                        y={py}
                        width={barW}
                        height={bh}
                        rx={2}
                        fill={s.color}
                        opacity={hoverIdx === null || hoverIdx === idx ? 0.92 : 0.45}
                      />
                    );
                  })}
                </g>
              );
            })}

          {/* Instant 0ms Crosshair & Active Dots */}
          {type !== "bar" && hoverIdx !== null && (
            <g className="hv-chart-tracker" pointerEvents="none">
              <line
                x1={hoveredX}
                x2={hoveredX}
                y1={margin.top}
                y2={baselineY}
                className="hv-chart-crosshair"
              />
              {seriesPaths.map((s) => {
                const pt = s.pts[hoverIdx];
                if (!pt) return null;
                return (
                  <g key={s.key}>
                    <circle cx={pt.x} cy={pt.y} r={5} className="hv-chart-dot-halo" />
                    <circle cx={pt.x} cy={pt.y} r={3} fill={s.color} />
                  </g>
                );
              })}
            </g>
          )}

          {/* X Axis Ticks */}
          {xTickIndices.map((idx) => (
            <text
              key={idx}
              x={xForIndex(idx)}
              y={baselineY + 16}
              textAnchor={
                idx === 0 && type !== "bar"
                  ? "start"
                  : idx === n - 1 && type !== "bar"
                    ? "end"
                    : "middle"
              }
              className="hv-chart-tick"
            >
              {String(data[idx]?.[categoryKey] ?? "")}
            </text>
          ))}

          {xAxisLabel && (
            <text
              x={margin.left + plotW / 2}
              y={height - 4}
              textAnchor="middle"
              className="hv-chart-x-title"
            >
              {xAxisLabel}
            </text>
          )}
        </svg>

        {/* Zero-lag Floating Tooltip (Direct position, no spring lag) */}
        {hoveredRow && (
          <div
            className="hv-chart-tooltip"
            style={{
              transform: `translate3d(${Math.round(tooltipLeft)}px, ${Math.round(tooltipTop)}px, 0)`,
            }}
          >
            <div className="hv-chart-tooltip-head">{String(hoveredRow[categoryKey] ?? "")}</div>
            <div className="hv-chart-tooltip-rows">
              {visibleSeries.map((s) => {
                const raw = Number(hoveredRow[s.key]);
                const val = Number.isFinite(raw) ? raw : 0;
                return (
                  <div key={s.key} className="hv-chart-tooltip-row">
                    <span className="hv-chart-tooltip-key">
                      <span className="hv-chart-swatch" style={{ background: s.color }} />
                      <span>{s.label}</span>
                    </span>
                    <strong className="hv-chart-tooltip-val">{formatTooltipNum(val, unit)}</strong>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {/* Interactive Series Legend */}
      <div className="hv-chart-legend" role="group" aria-label="Chart legend">
        {series.map((s) => {
          const hidden = Boolean(hiddenKeys[s.key]);
          return (
            <button
              key={s.key}
              type="button"
              className={`hv-chart-legend-btn${hidden ? " hidden-series" : ""}`}
              onClick={() => toggleSeries(s.key)}
            >
              <span className="hv-chart-swatch" style={{ background: s.color }} />
              <span>{s.label}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
};
