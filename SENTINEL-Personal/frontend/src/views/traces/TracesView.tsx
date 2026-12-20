import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { Tile } from "../../shared/Tile";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { ms, TRACE_SOURCES, type SpanRow, type TraceDetail, type TraceSummary } from "./types";
import { formatTime } from "../../shared/time";

function depthOf(spans: SpanRow[]): Record<string, number> {
  const byId = Object.fromEntries(spans.map((s) => [s.span_id, s]));
  const out: Record<string, number> = {};
  const d = (s: SpanRow, guard = 0): number => {
    if (out[s.span_id] !== undefined) return out[s.span_id];
    const parent = byId[s.parent_id];
    out[s.span_id] = parent && guard < 50 ? d(parent, guard + 1) + 1 : 0;
    return out[s.span_id];
  };
  spans.forEach((s) => d(s));
  return out;
}

/** One trace as a waterfall: each span's start and length against the whole trace. */
export function Waterfall({ trace }: { trace: TraceDetail }) {
  const [open, setOpen] = useState<string | null>(null);
  const depth = depthOf(trace.spans);
  const total = Math.max(trace.duration_ms, 1);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 3, fontSize: 12 }}>
      {trace.spans.map((s) => (
        <div key={s.span_id}>
          <button
            type="button"
            onClick={() => setOpen(open === s.span_id ? null : s.span_id)}
            style={{ display: "grid", gridTemplateColumns: "minmax(220px, 38%) 1fr", gap: 8, width: "100%", background: "none", border: "none", padding: 0, cursor: "pointer", color: "var(--text)", textAlign: "left" }}
          >
            <span style={{ paddingLeft: depth[s.span_id] * 12, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              <strong>{s.service}</strong> {s.name}
            </span>
            <span style={{ position: "relative", height: 16, background: "var(--panel-solid)", borderRadius: 3 }}>
              <span
                data-testid="span-bar"
                title={`${ms(s.duration_ms)} at +${ms(s.offset_ms)}`}
                style={{
                  position: "absolute",
                  left: `${(s.offset_ms / total) * 100}%`,
                  width: `${Math.max((s.duration_ms / total) * 100, 0.5)}%`,
                  top: 2,
                  bottom: 2,
                  borderRadius: 2,
                  background: s.error ? "var(--crit)" : "var(--brand)",
                }}
              />
            </span>
          </button>
          {open === s.span_id && (
            <div style={{ margin: "4px 0 6px", padding: 8, border: "1px solid var(--line)", borderRadius: 4 }}>
              <div>
                {s.kind} · {ms(s.duration_ms)} · starts +{ms(s.offset_ms)}
                {s.status_message && <span style={{ color: "var(--crit)" }}> · {s.status_message}</span>}
              </div>
              {Object.entries(s.attributes).map(([k, v]) => (
                <div key={k} style={{ color: "var(--muted)" }}>
                  {k}: {v}
                </div>
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function TraceTile({ id }: { id: string }) {
  const api = useApi<TraceDetail>(`/api/traces/${encodeURIComponent(id)}`);
  return (
    <Tile title={`Trace ${id.slice(0, 12)}…`} state={api} minHeight={120}>
      {(d) => (
        <>
          <div style={{ fontSize: 13, marginBottom: 8 }}>
            {ms(d.duration_ms)} across {d.services.join(", ")} · {d.spans.length} spans
            {d.error && <strong style={{ color: "var(--crit)" }}> · error</strong>}
          </div>
          <Waterfall trace={d} />
        </>
      )}
    </Tile>
  );
}

/** Traces: recent sampled traces (every error and slow request, a share of the rest), filtered, and one trace's waterfall. */
export function TracesView() {
  const [params, setParams] = useSearchParams();
  const service = params.get("service") ?? "";
  const operation = params.get("operation") ?? "";
  const errors = params.get("errors") === "true";
  const trace = params.get("trace");
  const q = new URLSearchParams();
  if (service) q.set("service", service);
  if (operation) q.set("operation", operation);
  if (errors) q.set("errors", "true");
  const api = useApi<{ traces: TraceSummary[] }>(`/api/traces?${q.toString()}`);
  const set = (k: string, v: string | null) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    setParams(next);
  };
  return (
    <ViewFrame title="Traces (last hour)">
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", fontSize: 13 }}>
          <input aria-label="Service" placeholder="Service" value={service} onChange={(e) => set("service", e.target.value || null)} style={{ padding: "4px 8px", border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }} />
          <input aria-label="Operation" placeholder="Operation" value={operation} onChange={(e) => set("operation", e.target.value || null)} style={{ padding: "4px 8px", border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }} />
          <label>
            <input type="checkbox" checked={errors} onChange={(e) => set("errors", e.target.checked ? "true" : null)} /> Errors only
          </label>
          <Link to="/services">Services</Link>
        </div>
        <Tile
          title="Traces"
          state={api}
          minHeight={140}
          sources={TRACE_SOURCES}
          empty="No traces match. Only errors, slow requests and a sample of the rest are kept."
          isEmpty={(d) => !(d.traces ?? []).length}
        >
          {(d) => (
            <DataTable
              rows={d.traces.map((t) => ({ ...t, when: formatTime(t.started_at, "time"), took: ms(t.duration_ms), status: t.error ? "error" : "ok" }))}
              columns={[
                { key: "when", label: "Time" },
                { key: "service", label: "Service" },
                { key: "operation", label: "Operation" },
                { key: "took", label: "Duration" },
                { key: "status", label: "Status" },
                { key: "trace_id", label: "", render: (r) => <button type="button" onClick={() => set("trace", String(r.trace_id))} style={{ background: "none", border: "none", color: "var(--brand)", cursor: "pointer", padding: 0 }}>Open</button> },
              ]}
            />
          )}
        </Tile>
        {trace && <TraceTile id={trace} />}
      </div>
    </ViewFrame>
  );
}
