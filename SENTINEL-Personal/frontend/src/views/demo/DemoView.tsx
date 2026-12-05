import { Link } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface DemoAppTile {
  app_id: string;
  status: HealthStatus;
}

interface DemoIssue extends Record<string, unknown> {
  component_id: string;
  status: HealthStatus;
  reason: string;
}

interface DemoProblem extends Record<string, unknown> {
  id: string;
  root: string;
  severity?: string;
  layer?: string;
}

interface SwitchItem {
  key: string;
  on: boolean;
}

/** Demo mode overview showing synthetic apps, demo issues and switch state. */
export function DemoView() {
  const health = useApi<{ apps?: DemoAppTile[]; issues?: DemoIssue[] }>("/api/demo/health");
  const problems = useApi<{ problems?: DemoProblem[] }>("/api/demo/problems");
  const switches = useApi<{ views?: SwitchItem[] }>("/api/switches");

  const apps = health.data?.apps ?? [];
  const issues = health.data?.issues ?? [];
  const demoProblems = problems.data?.problems ?? [];
  const demoSwitch = (switches.data?.views ?? []).find((s) => s.key === "demo");

  return (
    <ViewFrame title="Demo mode" loading={health.loading && !health.data} error={health.error ?? problems.error}>
      <div
        role="status"
        style={{
          padding: "8px 12px",
          borderRadius: 6,
          background: "var(--panel)",
          border: "1px solid var(--warn)",
          color: "var(--warn)",
          fontSize: 13,
          fontWeight: 600,
        }}
      >
        Demo data, not from any real system
      </div>

      <div style={{ fontSize: 13, color: "var(--muted)" }}>
        Demo switch state: <strong>demo: {demoSwitch ? (demoSwitch.on ? "ON" : "OFF") : "unknown"}</strong>
      </div>

      <h3 style={{ margin: "4px 0 0", fontSize: 15 }}>Demo applications</h3>
      {apps.length === 0 && !health.loading ? (
        <EmptyState message="No demo applications loaded." />
      ) : (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))", gap: 12 }}>
          {apps.map((a) => (
            <Link
              key={a.app_id}
              to={`/apps/${a.app_id}`}
              style={{
                background: "var(--panel)",
                border: "1px solid var(--line)",
                borderRadius: 8,
                padding: 12,
                textDecoration: "none",
                color: "var(--text)",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
              }}
            >
              <span style={{ fontWeight: 600 }}>{a.app_id}</span>
              <StatusPill status={a.status} />
            </Link>
          ))}
        </div>
      )}

      <h3 style={{ margin: "8px 0 0", fontSize: 15 }}>Demo issues</h3>
      {issues.length === 0 && !health.loading ? (
        <EmptyState message="No demo issues loaded." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={issues}
            columns={[
              { key: "component_id", label: "Component" },
              { key: "status", label: "Status", render: (i) => <StatusPill status={i.status} /> },
              { key: "reason", label: "Reason" },
            ]}
          />
        </div>
      )}

      <h3 style={{ margin: "8px 0 0", fontSize: 15 }}>Demo problems</h3>
      {demoProblems.length === 0 && !problems.loading ? (
        <EmptyState message="No demo problems loaded." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={demoProblems}
            columns={[
              { key: "id", label: "ID" },
              { key: "root", label: "Root" },
              { key: "severity", label: "Severity", render: (p) => p.severity ?? p.layer ?? "—" },
            ]}
          />
        </div>
      )}
    </ViewFrame>
  );
}
