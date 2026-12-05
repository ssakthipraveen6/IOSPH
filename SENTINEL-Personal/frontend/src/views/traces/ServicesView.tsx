import { Link, useSearchParams } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { Tile } from "../../shared/Tile";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { ms, TRACE_SOURCES, type Edge, type ServiceDetail, type ServicesResponse } from "./types";

/** Service map: who calls whom, with calls and errors per link, drawn as columns by call depth. */
export function ServiceMap({ edges, selected, onSelect }: { edges: Edge[]; selected: string | null; onSelect: (s: string) => void }) {
  const names = Array.from(new Set(edges.flatMap((e) => [e.client, e.server])));
  const depth: Record<string, number> = {};
  const callers = new Set(edges.map((e) => e.server));
  names.filter((n) => !callers.has(n)).forEach((n) => (depth[n] = 0));
  for (let i = 0; i < names.length; i++) {
    for (const e of edges) {
      if (depth[e.client] !== undefined && (depth[e.server] === undefined || depth[e.server] < depth[e.client] + 1)) {
        depth[e.server] = Math.min(depth[e.client] + 1, names.length);
      }
    }
  }
  names.forEach((n) => (depth[n] ??= 0));
  const cols = Math.max(0, ...Object.values(depth)) + 1;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div style={{ display: "grid", gridTemplateColumns: `repeat(${cols}, minmax(140px, 1fr))`, gap: 12 }}>
        {Array.from({ length: cols }, (_, c) => (
          <div key={c} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {names
              .filter((n) => depth[n] === c)
              .map((n) => (
                <button
                  key={n}
                  type="button"
                  aria-pressed={selected === n}
                  onClick={() => onSelect(n)}
                  style={{
                    padding: "8px 10px",
                    borderRadius: 6,
                    textAlign: "left",
                    cursor: "pointer",
                    border: `1px solid ${selected === n ? "var(--brand)" : "var(--line)"}`,
                    background: selected === n ? "var(--brand)" : "var(--panel-solid)",
                    color: selected === n ? "var(--brand-ink)" : "var(--text)",
                  }}
                >
                  {n}
                </button>
              ))}
          </div>
        ))}
      </div>
      <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: "var(--muted)" }}>
        {edges.map((e) => (
          <li key={`${e.client}>${e.server}`}>
            {e.client} → {e.server}: {e.calls.toLocaleString()} calls
            {e.errors > 0 && <span style={{ color: "var(--crit)" }}> · {e.errors} failed</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ServicePanel({ name }: { name: string }) {
  const api = useApi<ServiceDetail>(`/api/services/${encodeURIComponent(name)}`);
  return (
    <Tile title={`Operations of ${name}`} state={api} minHeight={120} empty="No requests in this window" isEmpty={(d) => d.operations.length === 0}>
      {(d) => (
        <>
          <DataTable
            rows={d.operations.map((o) => ({ ...o, p95: ms(o.p95_ms), traces: o.name }))}
            columns={[
              { key: "name", label: "Operation" },
              { key: "calls", label: "Calls" },
              { key: "errors", label: "Errors" },
              { key: "p95", label: "p95" },
              {
                key: "traces",
                label: "",
                render: (r) => <Link to={`/traces?service=${encodeURIComponent(name)}&operation=${encodeURIComponent(String(r.name))}`}>Traces</Link>,
              },
            ]}
          />
          <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 8 }}>
            Called by: {d.callers.map((e) => e.client).join(", ") || "nobody traced"} · Calls: {d.callees.map((e) => e.server).join(", ") || "nothing traced"}
          </div>
        </>
      )}
    </Tile>
  );
}

/** Services: every traced service with calls, errors and p95, the service map, and one service's operations. */
export function ServicesView() {
  const api = useApi<ServicesResponse>("/api/services?window_min=60");
  const [params, setParams] = useSearchParams();
  const selected = params.get("service");
  const select = (s: string) => setParams({ service: s });
  return (
    <ViewFrame title="Services (last hour)">
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <Tile
          title="Services"
          state={api}
          minHeight={120}
          sources={TRACE_SOURCES}
          empty="No traced services yet. Tracing is off until an app sets tracing.enabled and its servers get the Java agent."
          isEmpty={(d) => !(d.services ?? []).length}
        >
          {(d) => (
            <DataTable
              rows={d.services.map((s) => ({ ...s, p95: ms(s.p95_ms), errors_pct: `${s.error_pct}%` }))}
              columns={[
                { key: "name", label: "Service", render: (r) => <button type="button" onClick={() => select(String(r.name))} style={{ background: "none", border: "none", color: "var(--brand)", cursor: "pointer", padding: 0 }}>{String(r.name)}</button> },
                { key: "app", label: "App", render: (r) => (r.app ? <Link to={`/apps/${String(r.app)}`}>{String(r.app)}</Link> : "—") },
                { key: "rate_per_min", label: "Calls/min" },
                { key: "errors_pct", label: "Errors" },
                { key: "p95", label: "p95" },
              ]}
            />
          )}
        </Tile>
        <Tile title="Service map" state={api} minHeight={120} sources={TRACE_SOURCES} empty="No calls between services traced yet" isEmpty={(d) => !(d.edges ?? []).length}>
          {(d) => <ServiceMap edges={d.edges} selected={selected} onSelect={select} />}
        </Tile>
        {selected && <ServicePanel name={selected} />}
      </div>
    </ViewFrame>
  );
}
