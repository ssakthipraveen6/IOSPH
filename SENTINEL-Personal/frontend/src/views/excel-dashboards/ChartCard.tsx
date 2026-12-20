import { useState } from "react";
import { apiFetch } from "../../api/client";
import { BarChart } from "../../shared/BarChart";
import { DataTable } from "../../shared/DataTable";
import { Donut } from "../../shared/Donut";
import { StatTile } from "../../shared/StatTile";
import { TimeSeries } from "../../shared/TimeSeries";
import { readApiError } from "../../shared/useApi";

export interface ExcelChartPayload {
  chart: string;
  title: string;
  type: "line" | "bar" | "pie" | "donut" | "stat" | "table";
  unit: string;
  x: string | null;
  y: string[];
  sorted_by: string | null;
  sort_dir: "asc" | "desc";
  top_n: number | null;
  sortable: string[];
  labels: string[];
  series: Array<{ name: string; values: Array<number | null> }>;
  rows_total: number;
  rows_shown: number;
  warnings: string[];
  rows?: Array<Record<string, unknown>>;
}

interface ChartCardProps {
  appId: string;
  initial: ExcelChartPayload;
}

function toEpochSeconds(iso: string): number {
  const ms = Date.parse(iso);
  return Number.isNaN(ms) ? 0 : Math.floor(ms / 1000);
}

/** Single Excel chart card with per-card sort override and type-based chart rendering. */
export function ChartCard({ appId, initial }: ChartCardProps) {
  const [chart, setChart] = useState<ExcelChartPayload>(initial);
  const [prevInitial, setPrevInitial] = useState<ExcelChartPayload>(initial);
  const [overrideError, setOverrideError] = useState<string | null>(null);

  if (initial !== prevInitial) {
    setPrevInitial(initial);
    setChart(initial);
    setOverrideError(null);
  }

  async function applyCardSort(nextBy: string, nextDir: "asc" | "desc") {
    setOverrideError(null);
    const params = new URLSearchParams({ chart: chart.chart, sort_dir: nextDir });
    if (nextBy) params.set("sort_by", nextBy);
    if (chart.top_n) params.set("top_n", String(chart.top_n));
    const r = await apiFetch(`/api/excel-dashboards/${encodeURIComponent(appId)}?${params.toString()}`);
    if (!r.ok) {
      setOverrideError(await readApiError(r));
      return;
    }
    const d = (await r.json()) as { charts?: ExcelChartPayload[] };
    const updated = (d.charts ?? []).find((c) => c.chart === chart.chart);
    if (updated) setChart(updated);
  }

  const dirLabel = chart.sort_dir === "asc" ? "ascending" : "descending";
  const sortSummary = chart.sorted_by
    ? `Showing ${chart.rows_shown} of ${chart.rows_total} rows, sorted by ${chart.sorted_by} (${dirLabel})`
    : `Showing ${chart.rows_shown} of ${chart.rows_total} rows`;

  return (
    <div
      data-testid={`chart-card-${chart.chart}`}
      style={{
        background: "var(--panel)",
        border: "1px solid var(--line)",
        borderRadius: 8,
        padding: 14,
        display: "flex",
        flexDirection: "column",
        gap: 10,
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8, flexWrap: "wrap" }}>
        <div>
          <div style={{ fontSize: 15, fontWeight: 700 }}>
            {chart.title}
            {chart.unit ? <span style={{ color: "var(--muted)", fontWeight: 400, marginLeft: 6 }}>({chart.unit})</span> : null}
          </div>
          <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 2 }}>{sortSummary}</div>
        </div>

        <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <select
            aria-label={`Sort ${chart.title}`}
            value={chart.sorted_by ?? ""}
            onChange={(e) => void applyCardSort(e.target.value, chart.sort_dir)}
            style={{ padding: "4px 6px", fontSize: 12, border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }}
          >
            <option value="">Default sort</option>
            {chart.sortable.map((col) => (
              <option key={col} value={col}>
                {col}
              </option>
            ))}
          </select>
          <select
            aria-label={`Order ${chart.title}`}
            value={chart.sort_dir}
            onChange={(e) => void applyCardSort(chart.sorted_by ?? "", e.target.value as "asc" | "desc")}
            style={{ padding: "4px 6px", fontSize: 12, border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }}
          >
            <option value="desc">Desc</option>
            <option value="asc">Asc</option>
          </select>
        </div>
      </div>

      {overrideError && (
        <div role="alert" style={{ color: "var(--crit)", fontSize: 12 }}>
          {overrideError}
        </div>
      )}

      {chart.type === "bar" && (
        <BarChart labels={chart.labels} series={chart.series} unit={chart.unit} />
      )}

      {chart.type === "line" && (
        <TimeSeries
          unit={chart.unit}
          series={chart.series.map((s) => ({
            label: s.name,
            points: chart.labels
              .map((lbl, idx): [number, number] | null => {
                const v = s.values[idx];
                return v === null || v === undefined ? null : [toEpochSeconds(lbl), v];
              })
              .filter((pt): pt is [number, number] => pt !== null),
          }))}
        />
      )}

      {(chart.type === "pie" || chart.type === "donut") && (
        <Donut
          slices={chart.labels
            .map((lbl, idx) => ({ label: lbl, value: chart.series[0]?.values[idx] ?? 0 }))
            .filter((s): s is { label: string; value: number } => typeof s.value === "number" && s.value > 0)}
        />
      )}

      {chart.type === "stat" && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 10 }}>
          {chart.series.map((s) => (
            <StatTile key={s.name} label={s.name} value={s.values[0] ?? null} unit={chart.unit} />
          ))}
        </div>
      )}

      {chart.type === "table" && (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={chart.rows ?? []}
            columns={
              chart.rows && chart.rows.length > 0
                ? Object.keys(chart.rows[0]).map((k) => ({ key: k, label: k }))
                : []
            }
          />
        </div>
      )}

      {chart.warnings.length > 0 && (
        <div style={{ fontSize: 12, color: "var(--muted)" }}>
          {chart.warnings.join(" · ")}
        </div>
      )}
    </div>
  );
}
