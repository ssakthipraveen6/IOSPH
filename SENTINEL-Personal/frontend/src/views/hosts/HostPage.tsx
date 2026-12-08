import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { CapacityBar } from "../../shared/CapacityBar";
import { FixRequestButton } from "../../shared/FixRequestButton";
import { ScopedChanges } from "../../shared/ScopedChanges";
import { ScopedLogs } from "../../shared/ScopedLogs";
import { StatTile } from "../../shared/StatTile";
import { Tile } from "../../shared/Tile";
import { TimeSeries, type SeriesData } from "../../shared/TimeSeries";
import { useApi } from "../../shared/useApi";
import { useTimeRange } from "../../shared/useTimeRange";

interface QueryResult {
  results: Array<{ query: string; series: Array<{ labels: Record<string, string>; points: [number, number][] }> }>;
}

// The same metrics the Hosts list reads, for one host, as lines over the chosen time range.
function hostQueries(host: string): Record<string, string> {
  const h = `host_name="${host.replace(/["\\]/g, "")}"`;
  return {
    CPU: `100 * (1 - avg(rate({__name__=~"system_cpu_time(_seconds_total)?",state="idle",${h}}[5m])))`,
    Memory: `max({__name__=~"system_memory_utilization(_ratio)?",state="used",${h}}) * 100`,
    "Fullest disk": `max({__name__=~"system_filesystem_utilization(_ratio)?",${h}}) * 100`,
  };
}

function tone(pct: number | null | undefined) {
  return pct == null ? undefined : pct >= 95 ? "crit" : pct >= 85 ? "warn" : "ok";
}

interface DiskRow {
  mount: string;
  size: number;
  used_pct: number;
  days_until_full: number | null;
}

interface HostDetail {
  host: string;
  os: string | null;
  cpu_pct?: number | null;
  cpu_per_core: Array<{ cpu?: string; core?: string | number; pct: number }> | null;
  disks: DiskRow[];
  memory?: { used_pct?: number };
  network?: { bytes_per_sec?: number };
  top_processes: Array<{ name: string; cpu: number; mem: number }>;
  services_down: string[];
  fix_actions: Array<{ id: string; title: string; disabled: boolean; component_id?: string }>;
}

export function HostPage() {
  const { host } = useParams<{ host: string }>();
  const hostApi = useApi<HostDetail>(host ? `/api/hosts/${encodeURIComponent(host)}` : null);
  const [tab, setTab] = useState<"overview" | "resources" | "jvm" | "processes" | "logs" | "changes">("resources");

  const data = hostApi.data;
  const sortedDisks = [...(data?.disks ?? [])].sort((a, b) => b.used_pct - a.used_pct);

  const { from, to } = useTimeRange();
  const queries = hostQueries(host ?? "");
  // Wait for the host itself so a missing host does not also fire metric queries.
  const seriesApi = useApi<QueryResult>(
    data
      ? `/api/metrics/query?${new URLSearchParams([
          ...Object.values(queries).map((q) => ["q", q]),
          ["from", from.toISOString()],
          ["to", to.toISOString()],
        ])}`
      : null
  );
  const lines: SeriesData[] = Object.keys(queries).map((label, i) => ({
    label,
    points: seriesApi.data?.results[i]?.series[0]?.points ?? [],
  }));
  const cores = data?.cpu_per_core ?? [];
  const cpuNow =
    data?.cpu_pct != null
      ? Math.round(data.cpu_pct)
      : cores.length
        ? Math.round(cores.reduce((a, c) => a + c.pct, 0) / cores.length)
        : null;
  const hasPerCore = cores.length > 1;
  const memNow = data?.memory?.used_pct != null ? Math.round(data.memory.used_pct) : null;
  const diskNow = sortedDisks[0] ? Math.round(sortedDisks[0].used_pct) : null;
  const net = data?.network?.bytes_per_sec;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
        <h2 style={{ margin: 0, fontSize: 20 }}>{data?.host ?? host ?? ""}</h2>
        <Link to="/maintenance" style={{ marginLeft: "auto", fontSize: 12, color: "var(--muted)" }}>
          Maintenance
        </Link>
        <Link to="/features" style={{ fontSize: 12, color: "var(--muted)" }}>
          Switches
        </Link>
      </div>

      {hostApi.error && !data && (
        <div role="alert" style={{ color: "var(--crit)", fontSize: 13 }}>{hostApi.error}</div>
      )}

      <div style={{ display: "flex", gap: 8, borderBottom: "1px solid var(--line)", paddingBottom: 8 }}>
        {(["overview", "resources", "jvm", "processes", "logs", "changes"] as const).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setTab(t)}
            style={{
              padding: "6px 12px",
              borderRadius: 4,
              border: "1px solid var(--line)",
              background: tab === t ? "var(--brand)" : "var(--panel)",
              color: tab === t ? "#ffffff" : "var(--text)",
              cursor: "pointer",
              textTransform: "capitalize",
            }}
          >
            {t}
          </button>
        ))}
      </div>

      {tab === "resources" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 12 }}>
            <StatTile
              label="CPU now"
              value={cpuNow}
              unit="%"
              hint={hasPerCore ? `${cores.length} core(s)` : cpuNow != null ? "Overall CPU" : undefined}
              tone={tone(cpuNow)}
              loading={hostApi.loading && !data}
            />
            <StatTile label="Memory used" value={memNow} unit="%" tone={tone(memNow)} loading={hostApi.loading && !data} />
            <StatTile label="Fullest disk" value={diskNow} unit="%" hint={sortedDisks[0]?.mount} tone={tone(diskNow)} loading={hostApi.loading && !data} />
            <StatTile
              label="Network"
              value={net == null ? null : net >= 1e6 ? (net / 1e6).toFixed(1) : (net / 1e3).toFixed(1)}
              unit={net != null && net >= 1e6 ? " MB/s" : " KB/s"}
              hint="In + out, last 5 min"
              loading={hostApi.loading && !data}
            />
            <StatTile label="OS" value={data?.os ?? null} loading={hostApi.loading && !data} />
          </div>

          <Tile
            title="CPU, memory and fullest disk over time (%)"
            state={seriesApi}
            minHeight={180}
            isEmpty={() => lines.every((l) => l.points.length === 0)}
            empty="No metric history for this host in the chosen time range"
          >
            {() => <TimeSeries series={lines} unit="%" height={200} />}
          </Tile>

          <Tile
            title={hasPerCore ? "CPU per core" : "CPU utilization"}
            state={hostApi}
            minHeight={48}
            isEmpty={(d) => !(d.cpu_per_core && d.cpu_per_core.length > 0) && d.cpu_per_core !== null && d.cpu_pct == null}
            empty="No CPU samples"
          >
            {(d) =>
              d.cpu_per_core && d.cpu_per_core.length > 1 ? (
                <div data-testid="cpu-strip" style={{ display: "flex", flexWrap: "wrap", gap: 2 }}>
                  {d.cpu_per_core.map((c, i) => (
                    <div
                      key={String(c.cpu ?? c.core ?? i)}
                      title={`Core ${c.cpu ?? c.core ?? i}: ${c.pct}%`}
                      style={{
                        width: 10,
                        height: 18,
                        borderRadius: 2,
                        background: c.pct > 85 ? "var(--crit)" : c.pct > 60 ? "var(--warn)" : "var(--ok)",
                      }}
                    />
                  ))}
                </div>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {cpuNow != null && <CapacityBar pct={cpuNow} />}
                  <div style={{ fontSize: 12, color: "var(--muted)" }}>
                    Per-core figures are not sent by the agent (collector 0.160).
                  </div>
                </div>
              )
            }
          </Tile>

          <Tile title="Disks" state={hostApi} minHeight={80} empty="No disks">
            {() => (
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {sortedDisks.map((d) => (
                  <div
                    key={d.mount}
                    data-testid="disk-row"
                    style={{ display: "flex", alignItems: "center", gap: 12, fontSize: 13 }}
                  >
                    <span style={{ minWidth: 120 }}>{d.mount}</span>
                    <CapacityBar pct={d.used_pct} />
                  </div>
                ))}
              </div>
            )}
          </Tile>
        </div>
      )}

      {tab === "overview" && (
        <Tile title="Host overview" state={hostApi} minHeight={80}>
          {(d) => (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div style={{ color: "var(--muted)", fontSize: 13 }}>OS: {d.os ?? "Unknown"}</div>
              {d.fix_actions.length > 0 && (
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                  <span style={{ fontSize: 13, fontWeight: 600 }}>Fix actions:</span>
                  {d.fix_actions.map((fa) =>
                    fa.component_id ? (
                      <FixRequestButton
                        key={`${fa.component_id}-${fa.id}`}
                        componentId={fa.component_id}
                        actionId={fa.id}
                        label={`Request ${fa.title}`}
                        disabled={fa.disabled}
                      />
                    ) : null
                  )}
                </div>
              )}
            </div>
          )}
        </Tile>
      )}
      {tab === "jvm" && <div style={{ color: "var(--muted)", fontSize: 13 }}>No JVM data.</div>}
      {tab === "processes" && <div style={{ color: "var(--muted)", fontSize: 13 }}>No process data.</div>}
      {tab === "logs" && <ScopedLogs host={host} />}
      {tab === "changes" && <ScopedChanges host={host} />}
    </div>
  );
}
