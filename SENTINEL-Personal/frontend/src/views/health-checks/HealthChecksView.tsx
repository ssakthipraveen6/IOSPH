import { useState } from "react";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { KpiStrip } from "../../shared/KpiStrip";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { formatTime } from "../../shared/time";

interface CheckRow extends Record<string, unknown> {
  id: string;
  name: string;
  kind: string;
  status: HealthStatus;
  success_24h_pct: number | null;
  duration_ms: number | null;
  message: string | null;
  last_run: string | null;
  down_kind?: string | null;
}

interface JourneyFailure extends Record<string, unknown> {
  journey?: string;
  run_id: string;
  step_id: string;
  step_name?: string;
  error?: string;
  has_screenshot?: boolean;
}

interface JourneyRunRow extends Record<string, unknown> {
  journey: string;
  up: boolean;
  at: string | null;
  duration_ms?: number | null;
  steps?: Array<{ name?: string; ok?: boolean; state?: string }>;
}

/** Health checks table and synthetic Journeys tab with failed-step screenshots. */
export function HealthChecksView() {
  const [tab, setTab] = useState<"checks" | "journeys">("checks");
  const [journeyApp, setJourneyApp] = useState("");
  const checks = useApi<{ checks?: CheckRow[] }>("/api/checks");
  const apps = useApi<{ apps?: Array<{ app: string; name?: string }> }>(tab === "journeys" ? "/api/apps" : null);
  const appIds = (apps.data?.apps ?? []).map((a) => a.app);
  const selectedApp = journeyApp || appIds[0] || "";
  const journeys = useApi<{ runs?: JourneyRunRow[]; failures?: JourneyFailure[] }>(
    tab === "journeys" && selectedApp ? `/api/journeys/${encodeURIComponent(selectedApp)}` : null
  );

  const rows = checks.data?.checks ?? [];
  const failures = journeys.data?.failures ?? [];
  const runs = journeys.data?.runs ?? [];
  const passingChecks = rows.filter((r) => r.status === "healthy").length;
  const failingChecks = rows.filter((r) => r.status === "critical" || r.status === "warning").length;
  const durations = rows.map((r) => r.duration_ms).filter((v): v is number => v !== null);
  const avgDuration = durations.length ? `${Math.round(durations.reduce((a, b) => a + b, 0) / durations.length)} ms` : "—";

  return (
    <ViewFrame
      title="Health checks"
      loading={tab === "checks" ? checks.loading && !checks.data : journeys.loading && !journeys.data}
      error={tab === "checks" ? checks.error : journeys.error}
      actions={
        <div style={{ display: "flex", gap: 6 }}>
          <button
            type="button"
            onClick={() => setTab("checks")}
            style={{
              padding: "6px 10px",
              borderRadius: 4,
              border: "1px solid var(--line)",
              background: tab === "checks" ? "var(--brand)" : "var(--panel)",
              color: tab === "checks" ? "#fff" : "var(--text)",
              cursor: "pointer",
            }}
          >
            Checks
          </button>
          <button
            type="button"
            onClick={() => setTab("journeys")}
            style={{
              padding: "6px 10px",
              borderRadius: 4,
              border: "1px solid var(--line)",
              background: tab === "journeys" ? "var(--brand)" : "var(--panel)",
              color: tab === "journeys" ? "#fff" : "var(--text)",
              cursor: "pointer",
            }}
          >
            Journeys
          </button>
        </div>
      }
    >
      {tab === "checks" ? (
        rows.length === 0 && !checks.loading ? (
          <EmptyState message="No health checks configured." />
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <KpiStrip
              items={[
                { label: "Synthetic Probes", value: rows.length, sublabel: "URL & endpoint checks", tone: "brand" },
                { label: "Passing", value: passingChecks, sublabel: "Healthy responses", tone: "ok" },
                { label: "Degraded / Failing", value: failingChecks, sublabel: "Over budget or down", tone: failingChecks > 0 ? "crit" : "ok" },
                { label: "Avg Response", value: avgDuration, sublabel: "Mean probe latency", tone: "brand" },
              ]}
            />
            <div style={{ overflowX: "auto" }}>
              <DataTable
                rows={rows}
                columns={[
                  { key: "id", label: "Check" },
                  { key: "kind", label: "Kind" },
                  { key: "status", label: "Status", render: (r) => <StatusPill status={r.status} downKind={r.down_kind} /> },
                  {
                    key: "probe_signal",
                    label: "Probe",
                    render: (r) => (
                      <span
                        title={r.status}
                        style={{
                          fontWeight: 700,
                          color: r.status === "healthy" ? "var(--ok)" : r.status === "warning" ? "var(--warn)" : "var(--crit)",
                        }}
                      >
                        {r.status === "healthy" ? "● Pass" : r.status === "warning" ? "◐ Slow" : r.status === "critical" ? "✕ Fail" : "—"}
                      </span>
                    ),
                  },
                  { key: "message", label: "Reason", render: (r) => r.message ?? "" },
                  {
                    key: "duration_ms",
                    label: "Response (ms)",
                    render: (r) => (r.duration_ms == null ? "" : Math.round(r.duration_ms)),
                  },
                  {
                    key: "success_24h_pct",
                    label: "24h success %",
                    render: (r) => (r.success_24h_pct == null ? "No data" : `${r.success_24h_pct}%`),
                  },
                ]}
              />
            </div>
          </div>
        )
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
            App
            <select
              value={selectedApp}
              onChange={(e) => setJourneyApp(e.target.value)}
              style={{ padding: "6px 8px", border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }}
            >
              {appIds.map((id) => (
                <option key={id} value={id}>
                  {id}
                </option>
              ))}
            </select>
          </label>
          {runs.length === 0 ? (
            <EmptyState message="No journeys for this app. Add a journeys: list to the app's YAML file (see docs/guides/inventory.md)." />
          ) : (
            <DataTable
              rows={runs}
              columns={[
                { key: "journey", label: "Journey" },
                { key: "up", label: "Last run", render: (r) => <StatusPill status={r.up ? "healthy" : "critical"} /> },
                { key: "at", label: "When", render: (r) => (r.at ? formatTime(r.at, "short") : "") },
                {
                  key: "duration_ms",
                  label: "Time (ms)",
                  render: (r) => (r.duration_ms == null ? "" : Math.round(r.duration_ms)),
                },
                {
                  key: "steps",
                  label: "Steps passed",
                  render: (r) =>
                    r.steps && r.steps.length > 0 ? `${r.steps.filter((x) => x.ok).length} of ${r.steps.length}` : "",
                },
              ]}
            />
          )}
          {failures.map((f) => (
            <div
              key={`${f.run_id}-${f.step_id}`}
              style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12, display: "flex", flexDirection: "column", gap: 8 }}
            >
              <div style={{ fontSize: 13, fontWeight: 600 }}>
                {f.journey ? `${f.journey}: ` : ""}
                {f.step_name ?? f.step_id} failed. {f.error ?? ""}
              </div>
              {f.has_screenshot ? (
                <img
                  src={`/api/journeys/shot/${encodeURIComponent(f.run_id)}/${encodeURIComponent(f.step_id)}`}
                  alt={`Screenshot for failed step ${f.step_name ?? f.step_id}`}
                  style={{ maxWidth: 480, borderRadius: 4, border: "1px solid var(--line)" }}
                />
              ) : null}
            </div>
          ))}
        </div>
      )}
    </ViewFrame>
  );
}
