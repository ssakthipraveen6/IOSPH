import { useState } from "react";
import { apiFetch } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { EntityLink } from "../../shared/EntityLink";
import { TimeSeries, type SeriesData } from "../../shared/TimeSeries";
import { readApiError, useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { SelfSloTable } from "./SelfSloTable";

interface JobRow extends Record<string, unknown> {
  job: string;
  state: string;
  every_s: number;
  failures: number;
  duration_s?: number | null;
  timeout_s?: number;
  overruns?: number;
}

interface StoreRow extends Record<string, unknown> {
  store: string;
  node: string;
  up: boolean;
}

interface CollectorRow extends Record<string, unknown> {
  host: string;
  app: string;
  status: string;
  version: string | null;
  lateness_s: number | null;
}

interface DoctorCheck {
  flow?: string;
  ms?: number;
  state?: string;
  status?: string;
  ok?: boolean;
  detail?: string;
  message?: string;
}

interface GatewayRow extends Record<string, unknown> {
  site: string;
  queue: number | null;
  capacity: number | null;
  failed_per_s: number | null;
  refused_per_s: number | null;
  state: string;
}

interface PlatformData {
  victoria_nodes?: Array<{ url: string; up: boolean }>;
  clickhouse_nodes?: Array<{ url: string; up: boolean }>;
  postgres_up?: boolean;
  jobs?: JobRow[];
  breakers?: Array<{ kind: string; target: string }>;
  backups?: Array<{ target: string; ok: boolean }>;
  gateways?: GatewayRow[];
  series_over_budget?: Array<{ app: string; series: number; budget: number }>;
}

function num(v: number | null | undefined): string {
  return v === null || v === undefined ? "—" : String(v);
}

function UpCell({ up }: { up: boolean }) {
  return <span style={{ color: up ? "var(--ok)" : "var(--crit)", fontWeight: 600 }}>{up ? "Up" : "Down"}</span>;
}

export function PlatformHealthView() {
  const { data, error, loading } = useApi<PlatformData>("/api/platform");
  const collectorsApi = useApi<{ collectors?: CollectorRow[] }>("/api/collectors");
  const seriesApi = useApi<{ series?: SeriesData[] }>("/api/platform/series");
  const [doctorChecks, setDoctorChecks] = useState<DoctorCheck[] | null>(null);
  const [doctorError, setDoctorError] = useState<string | null>(null);

  async function runSelfCheck() {
    setDoctorError(null);
    const r = await apiFetch("/api/platform/doctor");
    if (!r.ok) {
      setDoctorError(await readApiError(r));
      return;
    }
    const d = (await r.json()) as { checks?: DoctorCheck[] };
    setDoctorChecks(d.checks ?? []);
  }

  const stores: StoreRow[] = data
    ? [
      ...(data.victoria_nodes ?? []).map((n) => ({ store: "VictoriaMetrics", node: n.url, up: n.up })),
      ...(data.clickhouse_nodes ?? []).map((n) => ({ store: "ClickHouse", node: n.url, up: n.up })),
      { store: "PostgreSQL", node: "configured database", up: Boolean(data.postgres_up) },
    ]
    : [];
  const breakers = data?.breakers ?? [];
  const backups = data?.backups ?? [];
  const collectors = collectorsApi.data?.collectors ?? [];

  const groupedDoctor = (doctorChecks ?? []).reduce<Record<string, DoctorCheck[]>>((acc, c) => {
    const st = c.state ?? c.status ?? (c.ok ? "ok" : "fail");
    acc[st] = [...(acc[st] ?? []), c];
    return acc;
  }, {});

  return (
    <ViewFrame
      title="Platform health"
      loading={loading && !data}
      error={error ? `Could not load platform health: ${error}` : doctorError}
      actions={
        <button
          type="button"
          onClick={() => void runSelfCheck()}
          style={{ padding: "6px 12px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}
        >
          Run self-check
        </button>
      }
    >
      {(seriesApi.data?.series ?? []).length > 0 && (
        <div className="kpi-card">
          <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 6 }}>Platform request &amp; store latency</div>
          <TimeSeries series={seriesApi.data?.series ?? []} unit="ms" height={150} />
        </div>
      )}
      {doctorChecks && (
        <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12, display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ fontSize: 14, fontWeight: 700 }}>Self-check results</div>
          {Object.entries(groupedDoctor).map(([st, list]) => (
            <div key={st} style={{ fontSize: 13 }}>
              <strong style={{ textTransform: "uppercase" }}>{st}</strong> ({list.length}):{" "}
              {list.map((c) => `${c.flow ?? "check"}${c.detail || c.message ? ` (${c.detail ?? c.message})` : ""}`).join(", ")}
            </div>
          ))}
        </div>
      )}

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Stores</h3>
      <DataTable
        rows={stores}
        columns={[
          { key: "store", label: "Store" },
          { key: "node", label: "Node" },
          { key: "up", label: "State", render: (r) => <UpCell up={r.up} /> },
        ]}
      />

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>SENTINEL's own service levels</h3>
      <SelfSloTable />

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Ingest gateway</h3>
      {(data?.gateways ?? []).length === 0 ? (
        <div style={{ fontSize: 13, color: "var(--muted)" }}>
          No gateway self-metrics yet. They arrive about a minute after the gateway restarts with the current config.
        </div>
      ) : (
        <DataTable
          rows={data?.gateways ?? []}
          columns={[
            { key: "site", label: "Site" },
            { key: "queue", label: "Send queue", render: (g) => (g.capacity ? `${num(g.queue)} of ${g.capacity}` : num(g.queue)) },
            { key: "failed_per_s", label: "Failed sends /s", render: (g) => num(g.failed_per_s) },
            { key: "refused_per_s", label: "Refused items /s", render: (g) => num(g.refused_per_s) },
            {
              key: "state",
              label: "State",
              render: (g) => (
                <span style={{ color: g.state === "ok" ? "var(--ok)" : "var(--warn)", fontWeight: 600 }}>
                  {g.state === "ok" ? "OK" : "Check"}
                </span>
              ),
            },
          ]}
        />
      )}

      {(data?.series_over_budget ?? []).length > 0 && (
        <div style={{ color: "var(--warn)", fontSize: 13 }}>
          Too many metric series:{" "}
          {(data?.series_over_budget ?? []).map((b) => `${b.app} ${b.series.toLocaleString()} (budget ${b.budget.toLocaleString()})`).join(", ")}.
          Look for a label with too many values (for example a build or request id) in that app's collector.
        </div>
      )}
      {breakers.length > 0 && (
        <div style={{ color: "var(--warn)", fontSize: 13 }}>
          Circuit breakers open: {breakers.map((b) => `${b.kind} ${b.target}`).join(", ")}
        </div>
      )}
      <div style={{ fontSize: 13, color: "var(--muted)" }}>
        Backups:{" "}
        {backups.length === 0
          ? "no backup status reported yet"
          : backups.map((b) => `${b.target} ${b.ok ? "OK" : "FAILED"}`).join(", ")}
      </div>

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Collectors</h3>
      <div style={{ overflowX: "auto" }}>
        <DataTable
          rows={collectors}
          columns={[
            { key: "host", label: "Host", render: (c) => <EntityLink kind="host" id={c.host} /> },
            { key: "app", label: "App", render: (c) => <EntityLink kind="app" id={c.app} /> },
            { key: "status", label: "State" },
            { key: "version", label: "Version", render: (c) => c.version ?? "—" },
            { key: "lateness_s", label: "Lateness (s)", render: (c) => (c.lateness_s !== null ? String(c.lateness_s) : "—") },
          ]}
        />
      </div>

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Background jobs</h3>
      <DataTable
        rows={data?.jobs ?? []}
        columns={[
          { key: "job", label: "Job" },
          { key: "state", label: "State" },
          { key: "every_s", label: "Interval (s)" },
          { key: "failures", label: "Failures" },
          { key: "duration_s", label: "Last run took (s)" },
          { key: "timeout_s", label: "Timeout (s)" },
          { key: "overruns", label: "Skipped (still running)" },
        ]}
      />
    </ViewFrame>
  );
}
