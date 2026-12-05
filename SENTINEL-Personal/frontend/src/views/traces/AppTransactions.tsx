import { Link } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { Tile } from "../../shared/Tile";
import { useApi } from "../../shared/useApi";
import { ms, TRACE_SOURCES, type ServicesResponse } from "./types";

/** App page "Transactions" tab: the app's traced services, and what they call. */
export function AppTransactions({ app }: { app: string }) {
  const api = useApi<ServicesResponse>("/api/services?window_min=60");
  return (
    <Tile
      title="Transactions (last hour)"
      state={api}
      minHeight={100}
      sources={TRACE_SOURCES}
      empty="No traces for this app. Set tracing.enabled in its YAML and add the Java agent ('sentinel agents render-tracing')."
      isEmpty={(d) => !(d.services ?? []).some((s) => s.app === app)}
    >
      {(d) => {
        const mine = d.services.filter((s) => s.app === app);
        const names = new Set(mine.map((s) => s.name));
        const out = d.edges.filter((e) => names.has(e.client));
        return (
          <>
            <DataTable
              rows={mine.map((s) => ({ ...s, p95: ms(s.p95_ms), errors_pct: `${s.error_pct}%` }))}
              columns={[
                { key: "name", label: "Service", render: (r) => <Link to={`/services?service=${encodeURIComponent(String(r.name))}`}>{String(r.name)}</Link> },
                { key: "rate_per_min", label: "Calls/min" },
                { key: "errors_pct", label: "Errors" },
                { key: "p95", label: "p95" },
              ]}
            />
            {out.length > 0 && (
              <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 8 }}>
                Calls: {out.map((e) => `${e.server} (${e.calls.toLocaleString()}${e.errors ? `, ${e.errors} failed` : ""})`).join(", ")}
              </div>
            )}
          </>
        );
      }}
    </Tile>
  );
}
