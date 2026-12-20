import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { DataTable, type Column } from "../../shared/DataTable";
import { StatTile } from "../../shared/StatTile";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { STATE_LABEL, useReadiness, type ReadinessState, type SignalCoverage, type SignalState, type SourceState } from "../../shared/readiness";
import { ViewFrame } from "../../shared/ViewFrame";
import { formatTime } from "../../shared/time";

const ORDER: ReadinessState[] = ["not_configured", "secret_missing", "error", "no_data", "stale", "ok", "off"];

function pillStatus(state: ReadinessState): HealthStatus {
  if (state === "ok") return "healthy";
  if (state === "off") return "disabled";
  if (state === "stale" || state === "no_data") return "warning";
  return "critical";
}

type Row = SourceState & Record<string, unknown>;
type SignalRow = SignalCoverage & Record<string, unknown>;

const SIGNAL_LABEL: Record<SignalState, string> = { needs_exporter: "Needs exporter", no_data: "No data yet", ok: "OK" };
const SIGNAL_ORDER: SignalState[] = ["needs_exporter", "no_data", "ok"];

const signalColumns: Column<SignalRow>[] = [
  {
    key: "state",
    label: "State",
    render: (r) => (
      <StatusPill status={r.state === "ok" ? "healthy" : r.state === "no_data" ? "warning" : "critical"} label={SIGNAL_LABEL[r.state]} />
    ),
    sort: (a, b) => SIGNAL_ORDER.indexOf(a.state) - SIGNAL_ORDER.indexOf(b.state),
  },
  { key: "app", label: "App" },
  { key: "title", label: "Signal" },
  { key: "metrics", label: "Metrics", render: (r) => r.metrics.join(", ") },
  { key: "reason", label: "Why" },
  { key: "fix", label: "How to fix" },
];

/** Data readiness: is each data source flowing, and if not, why and how to fix it. */
export function ReadinessView() {
  const { data, error, loading, reload } = useReadiness();
  const [params, setParams] = useSearchParams();
  const stateFilter = params.get("state") ?? "";
  const sourceFilter = params.get("source") ?? "";

  const rows = useMemo<Row[]>(
    () =>
      (data?.sources ?? [])
        .filter((s) => !stateFilter || s.state === stateFilter)
        .filter((s) => !sourceFilter || s.source === sourceFilter)
        .map((s) => ({ ...s })),
    [data, stateFilter, sourceFilter]
  );

  function setFilter(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }

  const columns: Column<Row>[] = [
    {
      key: "state",
      label: "State",
      render: (r) => <StatusPill status={pillStatus(r.state)} label={STATE_LABEL[r.state]} />,
      sort: (a, b) => ORDER.indexOf(a.state) - ORDER.indexOf(b.state),
    },
    { key: "label", label: "Source" },
    { key: "app", label: "App", render: (r) => r.app ?? "all" },
    { key: "reason", label: "Why" },
    { key: "fix", label: "How to fix", render: (r) => (r.state === "ok" || r.state === "off" ? "" : r.fix) },
    { key: "views", label: "Views affected", render: (r) => r.views.join(", ") },
    {
      key: "last_data",
      label: "Last data",
      render: (r) => (r.last_data ? formatTime(r.last_data, "short") : "never"),
    },
  ];

  const sourceIds = Array.from(new Set((data?.sources ?? []).map((s) => s.source)));
  const [showOkSignals, setShowOkSignals] = useState(false);
  const allSignals = useMemo(() => data?.signals ?? [], [data]);
  const signalRows = useMemo<SignalRow[]>(
    () => allSignals.filter((s) => showOkSignals || s.state !== "ok").map((s) => ({ ...s })),
    [allSignals, showOkSignals]
  );
  const missingSignals = allSignals.filter((s) => s.state !== "ok").length;

  return (
    <ViewFrame
      title="Data readiness"
      loading={loading && !data}
      error={error}
      actions={
        <button type="button" onClick={reload} style={{ fontSize: 12 }}>
          Check again
        </button>
      }
    >
      <p style={{ margin: 0, color: "var(--muted)", fontSize: 13 }}>
        Each data source the inventory uses, whether its data arrives, and what to fill in or open when it does not.
        {data?.demo ? " DEMO shows sample data, so every source is flowing." : ""}
        {data?.store_down ? " The metrics store is not reachable, so metric sources show no data." : ""}
      </p>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))", gap: 10 }}>
        {ORDER.map((st) => (
          <button
            key={st}
            type="button"
            onClick={() => setFilter("state", stateFilter === st ? "" : st)}
            aria-pressed={stateFilter === st}
            style={{ all: "unset", cursor: "pointer", outline: stateFilter === st ? "2px solid var(--brand)" : "none", borderRadius: 8 }}
          >
            <StatTile label={STATE_LABEL[st]} value={data ? data.summary.counts[st] ?? 0 : null} loading={loading && !data} />
          </button>
        ))}
      </div>
      <div style={{ display: "flex", gap: 8 }}>
        <select aria-label="Filter by source" value={sourceFilter} onChange={(e) => setFilter("source", e.target.value)}>
          <option value="">All sources</option>
          {sourceIds.map((id) => (
            <option key={id} value={id}>
              {data?.sources.find((s) => s.source === id)?.label ?? id}
            </option>
          ))}
        </select>
      </div>
      <DataTable rows={rows} columns={columns} loading={loading && !data} defaultSort={{ key: "state", dir: "asc" }} pageSize={50} />
      {allSignals.length > 0 && (
        <section aria-label="Golden signals" style={{ display: "grid", gap: 8 }}>
          <h3 style={{ margin: "12px 0 0", fontSize: 15 }}>Golden signals</h3>
          <p style={{ margin: 0, color: "var(--muted)", fontSize: 13 }}>
            {missingSignals} of {allSignals.length} app signals have no data. "Needs exporter" means no SENTINEL collector
            writes that metric: its tile and alert rules stay empty until the app exposes it to the gateway.
          </p>
          <label style={{ fontSize: 12 }}>
            <input type="checkbox" checked={showOkSignals} onChange={(e) => setShowOkSignals(e.target.checked)} /> Show signals with data
          </label>
          <DataTable rows={signalRows} columns={signalColumns} defaultSort={{ key: "state", dir: "asc" }} pageSize={50} />
        </section>
      )}
    </ViewFrame>
  );
}
