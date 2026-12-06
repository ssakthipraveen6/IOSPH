import { Link } from "react-router-dom";
import { Donut, type DonutSlice } from "./Donut";
import { TimeSeries, type SeriesData } from "./TimeSeries";

export interface BreakdownSlice extends DonutSlice {
  to?: string;
}

const DEFAULT_COLORS = ["var(--ok)", "var(--warn)", "var(--crit)", "var(--nodata)", "var(--brand)"];

/**
 * Two-thirds TimeSeries chart paired with a one-third Donut + ranked breakdown list.
 * Stacks vertically below 900px.
 */
export function ChartWithBreakdown({
  series,
  unit = "",
  height = 190,
  slices,
  breakdownTitle,
  onSelectSlice,
}: {
  series: SeriesData[];
  unit?: string;
  height?: number;
  slices: BreakdownSlice[];
  breakdownTitle?: string;
  onSelectSlice?: (label: string) => void;
}) {
  const total = slices.reduce((acc, s) => acc + s.value, 0);
  const ranked = [...slices].sort((a, b) => b.value - a.value);

  return (
    <div className="chart-with-breakdown">
      <div style={{ minWidth: 0 }}>
        <TimeSeries series={series} unit={unit} height={height} />
      </div>
      <div
        style={{
          display: "flex",
          flexDirection: "column",
          gap: 10,
          minWidth: 0,
        }}
      >
        {breakdownTitle && (
          <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.04em", color: "var(--muted)" }}>
            {breakdownTitle}
          </div>
        )}
        <Donut slices={slices} onSelect={onSelectSlice} />
        {ranked.length > 0 && (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {ranked.map((s, idx) => {
              const color = s.color ?? DEFAULT_COLORS[idx % DEFAULT_COLORS.length];
              const pct = total > 0 ? Math.round((s.value / total) * 100) : 0;
              const row = (
                <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, gap: 8 }}>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6, color: "var(--text)", fontWeight: 600 }}>
                      <span style={{ width: 8, height: 8, borderRadius: 999, background: color, display: "inline-block" }} />
                      {s.label}
                    </span>
                    <span style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
                      {s.value} ({pct}%)
                    </span>
                  </div>
                  <div className="well-inset" style={{ height: 5, borderRadius: 999, overflow: "hidden" }}>
                    <div style={{ width: `${pct}%`, height: "100%", background: color }} />
                  </div>
                </div>
              );
              if (s.to) {
                return (
                  <Link key={s.label} to={s.to} style={{ textDecoration: "none", color: "inherit", display: "block" }}>
                    {row}
                  </Link>
                );
              }
              return <div key={s.label}>{row}</div>;
            })}
          </div>
        )}
      </div>
    </div>
  );
}
