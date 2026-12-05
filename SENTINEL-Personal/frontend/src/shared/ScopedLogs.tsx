import { Skeleton } from "./Skeleton";
import { LOG_LEVEL_COLOR } from "./styles";
import { useApi } from "./useApi";

interface LogRow {
  at: string;
  component: string;
  host: string;
  level: string;
  message: string;
}

/** The latest WARN and ERROR log lines for one app, component or host. */
export function ScopedLogs({ app, component, host }: { app?: string; component?: string; host?: string }) {
  const params = new URLSearchParams({ level: "WARN" });
  if (app) params.set("app", app);
  if (component) params.set("component", component);
  if (host) params.set("host", host);
  const { data, error, loading, degraded } = useApi<{ lines?: LogRow[]; degraded?: boolean }>(`/api/logs?${params.toString()}`);
  const lines = data?.lines ?? [];

  if (error && !data) return <div role="alert" style={{ color: "var(--crit)", fontSize: 13 }}>Logs could not be loaded: {error}</div>;
  if (loading && !data) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        <Skeleton width="100%" height={24} />
        <Skeleton width="100%" height={24} />
        <Skeleton width="100%" height={24} />
      </div>
    );
  }
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {degraded && (
        <div role="status" style={{ color: "var(--warn)", fontSize: 13 }}>
          The log store is not answering, so these results may be incomplete.
        </div>
      )}
      {lines.length === 0 ? (
        <div style={{ color: "var(--muted)", fontSize: 13 }}>No recent warnings or errors.</div>
      ) : (
        <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, overflow: "hidden" }}>
          {lines.map((l, idx) => (
            <div
              key={`${l.at}-${idx}`}
              style={{ display: "grid", gridTemplateColumns: "180px 60px 160px 1fr", gap: 10, padding: "6px 10px", borderBottom: "1px solid var(--line)", fontSize: 12, fontFamily: "monospace" }}
            >
              <span style={{ color: "var(--muted)" }}>{l.at}</span>
              <span style={{ color: LOG_LEVEL_COLOR[l.level] ?? "var(--text)", fontWeight: 700 }}>{l.level}</span>
              <span style={{ color: "var(--muted)" }}>{l.component || l.host}</span>
              <span>{l.message}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
