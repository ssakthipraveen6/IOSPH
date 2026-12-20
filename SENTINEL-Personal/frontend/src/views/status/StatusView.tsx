import { Link } from "react-router-dom";
import { Skeleton } from "../../shared/Skeleton";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { RANK, overallBanner } from "./overall";
import { formatTime } from "../../shared/time";

interface StatusPayload {
  tools?: Array<{ app: string; name: string; status: HealthStatus }>;
  current_problems?: Array<{
    id: string;
    root: string;
    layer: string;
    affected_apps: string[];
    started_at: string;
    likely_change?: string | null;
  }>;
  planned_maintenance?: Array<{ number: string; ci: string; short_description: string; planned_start: string | null }>;
}

function when(iso: string | null): string {
  if (!iso) return "";
  return formatTime(iso, "short") || iso;
}

/** Status page for user teams: overall banner, every service, open problems, planned maintenance (7 days). */
export function StatusView() {
  const { data, error, loading } = useApi<StatusPayload>("/api/status", { refetchInterval: 60_000 });
  const tools = [...(data?.tools ?? [])].sort(
    (a, b) => (RANK[b.status] ?? 1) - (RANK[a.status] ?? 1) || a.name.localeCompare(b.name)
  );
  const problems = data?.current_problems ?? [];
  const planned = data?.planned_maintenance ?? [];
  const banner = overallBanner(tools);
  const names = new Map(tools.map((t) => [t.app, t.name]));

  return (
    <ViewFrame title="Service Status" loading={loading && !data} error={error}>
      {loading && !data ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <Skeleton width="100%" height={42} radius={6} />
          <Skeleton width="100%" height={42} radius={6} />
          <Skeleton width="100%" height={42} radius={6} />
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div
            data-testid="status-banner"
            style={{ display: "flex", alignItems: "center", gap: 12, padding: 14, borderRadius: 8, background: "var(--panel)", border: "1px solid var(--line)" }}
          >
            <StatusPill status={banner.status} />
            <strong>{banner.text}</strong>
            <span style={{ marginLeft: "auto", fontSize: 12, color: "var(--muted)" }}>Refreshes every minute</span>
          </div>

          <section>
            <h3 style={{ fontSize: 14, margin: "0 0 8px" }}>Services</h3>
            {tools.length === 0 ? (
              <div data-testid="empty-state" style={{ padding: 20, color: "var(--muted)" }}>
                No services configured.
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {tools.map((t) => (
                  <div
                    key={t.app}
                    data-testid="status-service"
                    style={{ display: "flex", justifyContent: "space-between", padding: 10, background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 6 }}
                  >
                    <Link to={`/apps/${encodeURIComponent(t.app)}`} style={{ color: "var(--text)", textDecoration: "none", fontWeight: 500 }}>
                      {t.name}
                    </Link>
                    <StatusPill status={t.status} />
                  </div>
                ))}
              </div>
            )}
          </section>

          <section data-testid="status-problems">
            <h3 style={{ fontSize: 14, margin: "0 0 8px" }}>Current problems ({problems.length})</h3>
            {problems.length === 0 ? (
              <div style={{ color: "var(--muted)", fontSize: 13 }}>No open problems.</div>
            ) : (
              problems.map((p) => (
                <div key={p.id} style={{ padding: 10, marginBottom: 6, background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 6 }}>
                  <Link to={`/problems?problem=${encodeURIComponent(p.id)}`} style={{ fontWeight: 600, color: "var(--text)" }}>
                    {p.root}
                  </Link>{" "}
                  <span style={{ fontSize: 12, color: "var(--muted)" }}>
                    ({p.layer}) since {when(p.started_at)}
                  </span>
                  <div style={{ fontSize: 12, marginTop: 4 }}>
                    Affects: {p.affected_apps.length ? p.affected_apps.map((a) => a.replace(/^app:/, "")).map((a) => names.get(a) ?? a).join(", ") : "no apps yet"}
                    {p.likely_change ? ` · likely change ${p.likely_change}` : ""}
                  </div>
                </div>
              ))
            )}
          </section>

          <section data-testid="status-maintenance">
            <h3 style={{ fontSize: 14, margin: "0 0 8px" }}>Planned maintenance, next 7 days ({planned.length})</h3>
            {planned.length === 0 ? (
              <div style={{ color: "var(--muted)", fontSize: 13 }}>Nothing planned.</div>
            ) : (
              planned.map((c) => (
                <div key={c.number} style={{ padding: 10, marginBottom: 6, background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 6, fontSize: 13 }}>
                  <strong>{when(c.planned_start)}</strong> · {c.number} · {c.short_description}{" "}
                  <span style={{ color: "var(--muted)" }}>({c.ci})</span>
                </div>
              ))
            )}
          </section>
        </div>
      )}
    </ViewFrame>
  );
}
