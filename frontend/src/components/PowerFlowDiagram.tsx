import React from "react";
import type { TelemetrySummary } from "../types";

interface PowerFlowDiagramProps {
  summary: TelemetrySummary | null;
}

function fmtW(watts: number): string {
  const abs = Math.abs(watts);
  if (abs >= 1000) return `${(watts / 1000).toFixed(2)} kW`;
  return `${Math.round(watts)} W`;
}

export const PowerFlowDiagram: React.FC<PowerFlowDiagramProps> = ({ summary }) => {
  const pvW = summary?.power_w ?? 0;
  const dcW = summary?.dc_power_w ?? 0;
  const eff = summary?.efficiency_pct ?? 0;
  const hasMeter = Boolean(summary?.has_meter);
  const feedInW = hasMeter ? summary?.feed_in_w ?? 0 : pvW;
  const purchaseW = hasMeter ? summary?.purchase_w ?? 0 : 0;
  const loadW = hasMeter ? summary?.load_w ?? 0 : 0;

  const pvActive = pvW > 15;
  const feedingGrid = feedInW > 15;
  const buyingGrid = purchaseW > 15;
  const loadActive = hasMeter && loadW > 15;

  const gridLabel = feedingGrid ? "Feed-in" : buyingGrid ? "Purchasing" : "Grid Standby";
  const gridReadout = feedingGrid ? fmtW(feedInW) : buyingGrid ? fmtW(purchaseW) : "0 W";
  const gridColorClass = feedingGrid
    ? "hv-flow-feed"
    : buyingGrid
    ? "hv-flow-buy"
    : "hv-flow-idle";

  return (
    <div className="hv-flow-wrap" aria-label="Live power flow diagram">
      <svg className="hv-flow-svg" viewBox="0 0 560 320" role="img" aria-label="PV to Inverter to Grid and Load power flow">
        {/* Base static conduits */}
        {/* PV (Left) -> Inverter (Center) */}
        <path d="M 148 160 L 236 160" className="hv-conduit-base" />
        {/* Inverter (Center) <-> Grid (Top) */}
        <path d="M 280 116 L 280 76" className="hv-conduit-base" />
        {/* Inverter (Center) -> Load (Bottom) */}
        <path d="M 280 204 L 280 244" className="hv-conduit-base" />

        {/* Animated directional flow overlays */}
        {pvActive && (
          <path d="M 148 160 L 236 160" className="hv-conduit-flow hv-flow-solar" />
        )}
        {feedingGrid && (
          <path d="M 280 116 L 280 76" className="hv-conduit-flow hv-flow-feed" />
        )}
        {buyingGrid && (
          <path d="M 280 76 L 280 116" className="hv-conduit-flow hv-flow-buy" />
        )}
        {loadActive && (
          <path d="M 280 204 L 280 244" className="hv-conduit-flow hv-flow-load" />
        )}

        {/* TOP NODE: GRID */}
        <g transform="translate(185, 10)">
          <rect
            width="190"
            height="66"
            rx="6"
            className={`hv-node-box ${feedingGrid || buyingGrid ? "active" : ""}`}
          />
          <g transform="translate(16, 21)" className={`hv-node-icon ${gridColorClass}`}>
            <path d="M12 2L8 10h8L12 2zM6 10h12M4 16h16M8 10l-3 10M16 10l3 10M7 16l10-6M17 16L7 10" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </g>
          <text x="50" y="27" className="hv-svg-label">Grid · {gridLabel}</text>
          <text x="50" y="50" className={`hv-svg-val ${gridColorClass}`}>
            {summary ? gridReadout : "--"}
          </text>
        </g>

        {/* LEFT NODE: TOTAL PV */}
        <g transform="translate(8, 118)">
          <rect
            width="140"
            height="84"
            rx="6"
            className={`hv-node-box ${pvActive ? "active" : ""}`}
          />
          <g transform="translate(14, 14)" className="hv-node-icon hv-flow-solar">
            <circle cx="10" cy="10" r="3.5" fill="none" stroke="currentColor" strokeWidth="1.7" />
            <path d="M10 2v2M10 16v2M2 10h2M16 10h2M4.3 4.3l1.4 1.4M14.3 14.3l1.4 1.4M4.3 15.7l1.4-1.4M14.3 5.7l1.4-1.4" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
          </g>
          <text x="42" y="29" className="hv-svg-label">Total PV</text>
          <text x="16" y="55" className="hv-svg-val hv-flow-solar">
            {summary ? fmtW(pvW) : "--"}
          </text>
          <text x="16" y="72" className="hv-svg-sub">
            {summary ? `DC ${fmtW(dcW)}` : "Awaiting data"}
          </text>
        </g>

        {/* CENTER NODE: INVERTER */}
        <g transform="translate(236, 116)">
          <rect width="88" height="88" rx="8" className="hv-node-hub" />
          <g transform="translate(32, 12)" className="hv-node-icon">
            <rect x="2" y="3" width="20" height="18" rx="2" fill="none" stroke="currentColor" strokeWidth="1.7" />
            <path d="M6 12c1.5-3 3.5-3 5 0s3.5 3 5 0" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
          </g>
          <text x="44" y="52" textAnchor="middle" className="hv-svg-hub-title">Inverter</text>
          <text x="44" y="67" textAnchor="middle" className="hv-svg-sub">
            {summary ? summary.state || "Online" : "Idle"}
          </text>
          <text x="44" y="80" textAnchor="middle" className="hv-svg-sub">
            {summary && eff > 0 ? `${eff.toFixed(1)}%` : "--"}
          </text>
        </g>

        {/* RIGHT INFO BADGE: GRID VOLTAGE & TEMP */}
        <g transform="translate(366, 128)">
          <rect width="184" height="64" rx="6" className="hv-node-box" />
          <text x="14" y="23" className="hv-svg-label">Grid Bus &amp; Thermal</text>
          <text x="14" y="42" className="hv-svg-meta">
            {summary ? `${summary.grid_v.toFixed(1)} V · ${summary.grid_hz.toFixed(2)} Hz` : "-- V · -- Hz"}
          </text>
          <text x="14" y="56" className="hv-svg-sub">
            {summary ? `Inverter ${summary.temp_c.toFixed(1)} °C` : "Temp -- °C"}
          </text>
        </g>
        <path d="M 324 160 L 366 160" className="hv-conduit-thin" />

        {/* BOTTOM NODE: TOTAL LOAD */}
        <g transform="translate(185, 244)">
          <rect
            width="190"
            height="66"
            rx="6"
            className={`hv-node-box ${loadActive ? "active" : ""}`}
          />
          <g transform="translate(16, 20)" className="hv-node-icon hv-flow-load">
            <path d="M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-9.5z" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
            <path d="M9 21v-6h6v6" fill="none" stroke="currentColor" strokeWidth="1.6" />
          </g>
          <text x="50" y="27" className="hv-svg-label">Total Load</text>
          <text x="50" y="50" className={`hv-svg-val ${hasMeter ? "hv-flow-load" : "hv-flow-idle"}`}>
            {!summary ? "--" : hasMeter ? fmtW(loadW) : "CT Meter Req."}
          </text>
        </g>
      </svg>
    </div>
  );
};
