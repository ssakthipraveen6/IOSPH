import { Link } from "react-router-dom";
import { Skeleton } from "../../shared/Skeleton";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

export function StatusView() {
  const { data, error, loading } = useApi<{ tools?: Array<{ app: string; name: string; status: HealthStatus }> }>("/api/status");
  const tools = data?.tools ?? [];

  return (
    <ViewFrame title="Service Status" loading={loading && !data} error={error}>
      {loading && !data ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <Skeleton width="100%" height={42} radius={6} />
          <Skeleton width="100%" height={42} radius={6} />
          <Skeleton width="100%" height={42} radius={6} />
        </div>
      ) : tools.length === 0 ? (
        <div data-testid="empty-state" style={{ padding: 20, color: "var(--muted)" }}>
          No services configured.
        </div>
      ) : (
        tools.map((t) => (
          <div key={t.app} style={{ display: "flex", justifyContent: "space-between", padding: 10, background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 6 }}>
            <Link to={`/apps/${encodeURIComponent(t.app)}`} style={{ color: "var(--text)", textDecoration: "none", fontWeight: 500 }}>
              {t.name}
            </Link>
            <StatusPill status={t.status} />
          </div>
        ))
      )}
    </ViewFrame>
  );
}
