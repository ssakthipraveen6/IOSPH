import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { apiFetch } from "../../api/client";
import { Skeleton } from "../../shared/Skeleton";
import { readApiError, useApi } from "../../shared/useApi";
import { useRole } from "../../shared/useRole";
import { ViewFrame } from "../../shared/ViewFrame";
import { inputStyle, LOG_LEVEL_COLOR } from "../../shared/styles";
import { useEnv } from "../../shell/EnvContext";
import { mergeTail } from "./tail";

interface LogRow {
  at: string;
  app: string;
  component: string;
  host: string;
  level: string;
  message: string;
  delay_s?: number | null;
  late?: boolean;
  redacted?: boolean;
}

function lateLabel(sec: number): string {
  return sec >= 3600 ? `${Math.round(sec / 3600)} h` : `${Math.max(1, Math.round(sec / 60))} min`;
}

const badgeStyle = {
  marginRight: 6,
  padding: "0 5px",
  borderRadius: 3,
  fontSize: 10,
  fontFamily: "inherit",
  border: "1px solid var(--line)",
} as const;

interface LogsResponse {
  lines?: LogRow[];
  next_before?: string | null;
  degraded?: boolean;
}

interface FacetsResponse {
  app?: Array<[string, number]>;
  component?: Array<[string, number]>;
  host?: Array<[string, number]>;
  level?: Array<[string, number]>;
}

interface VolumeResponse {
  buckets?: Array<{ at?: string; ts?: number; count?: number }>;
}

export function LogsView() {
  const navigate = useNavigate();
  const [lines, setLines] = useState<LogRow[]>([]);
  const [nextBefore, setNextBefore] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const canCreateAlert = useRole().atLeast("operator");
  const [level, setLevel] = useState("");
  const [appFilter, setAppFilter] = useState("");
  const [componentFilter, setComponentFilter] = useState("");
  const [hostFilter, setHostFilter] = useState("");
  const [queryPath, setQueryPath] = useState("/api/logs?");
  const [moreError, setMoreError] = useState<string | null>(null);
  const [logTab, setLogTab] = useState<"lines" | "patterns" | "query">("lines");
  const [tailOn, setTailOn] = useState(false);
  const [saveName, setSaveName] = useState("");
  const [contextLines, setContextLines] = useState<LogRow[] | null>(null);
  const [advSql, setAdvSql] = useState("");
  const [advRows, setAdvRows] = useState<Array<Record<string, unknown>> | null>(null);

  const env = useEnv();
  const { data, error, loading, degraded, reload } = useApi<LogsResponse>(queryPath, {
    keepPreviousData: true,
    // Final plan F1: while tail is on, only the tail timer asks for new lines.
    refetchInterval: false,
  });
  // Facets, volume, saved searches, and patterns follow the current filters.
  const filterQs = queryPath.slice(queryPath.indexOf("?") + 1);
  const facets = useApi<FacetsResponse>(`/api/logs/facets?${filterQs}`, { keepPreviousData: true });
  const volume = useApi<VolumeResponse>(`/api/logs/volume?${filterQs}`, { keepPreviousData: true });
  const savedApi = useApi<{ searches?: Array<{ id: string; name: string; query: string }> }>("/api/logs/saved");
  const patternsApi = useApi<{ patterns?: Array<{ template: string; count: number }> }>(
    logTab === "patterns" ? `/api/logs/patterns?${filterQs}` : null,
  );

  // Live tail (final plan F1): ask only for lines newer than the newest one shown, put them
  // on top, keep at most TAIL_MAX_LINES, and pause while the browser tab is hidden.
  const newestRef = useRef<string | null>(null);
  useEffect(() => {
    if (lines.length > 0) newestRef.current = lines[0].at;
  }, [lines]);
  useEffect(() => {
    if (!tailOn) return;
    const id = window.setInterval(() => {
      if (document.visibilityState === "hidden") return;
      const params = new URLSearchParams(filterQs);
      if (newestRef.current) params.set("after", newestRef.current);
      void apiFetch(`/api/logs/tail?${params.toString()}`)
        .then((r) => (r.ok ? r.json() : null))
        .then((d: LogsResponse | null) => {
          if (d?.lines && d.lines.length > 0) setLines((prev) => mergeTail(prev, d.lines ?? []));
        })
        .catch(() => {});
    }, 3000);
    return () => window.clearInterval(id);
  }, [tailOn, filterQs]);

  async function saveCurrentSearch() {
    if (!saveName.trim()) return;
    const r = await apiFetch("/api/logs/saved", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: saveName.trim(), query: filterQs }),
    });
    if (r.ok) {
      setSaveName("");
      savedApi.reload();
    }
  }

  async function deleteSavedSearch(id: string) {
    const r = await apiFetch(`/api/logs/saved/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (r.ok) savedApi.reload();
  }

  async function openContext(row: LogRow) {
    const r = await apiFetch(`/api/logs/context?at=${encodeURIComponent(row.at)}&host=${encodeURIComponent(row.host)}`);
    if (r.ok) {
      const d = (await r.json()) as { lines?: LogRow[] };
      setContextLines(d.lines ?? []);
    }
  }

  async function runAdvancedQuery() {
    const r = await apiFetch("/api/logs/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: advSql }),
    });
    if (r.ok) {
      const d = (await r.json()) as { rows?: Array<Record<string, unknown>>; lines?: Array<Record<string, unknown>> };
      setAdvRows(d.rows ?? d.lines ?? []);
    }
  }

  useEffect(() => {
    setAppFilter("");
    setComponentFilter("");
    setHostFilter("");
    setLevel("");
    setQ("");
    setQueryPath("/api/logs?");
  }, [env]);

  useEffect(() => {
    if (!data) return;
    setLines(data.lines ?? []);
    setNextBefore(data.next_before ?? null);
  }, [data]);

  function buildParams(overrides?: { app?: string; component?: string; host?: string; level?: string }) {
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    const lv = overrides?.level ?? level;
    const ap = overrides?.app ?? appFilter;
    const cp = overrides?.component ?? componentFilter;
    const hs = overrides?.host ?? hostFilter;
    if (lv) params.set("level", lv);
    if (ap) params.set("app", ap);
    if (cp) params.set("component", cp);
    if (hs) params.set("host", hs);
    return params;
  }

  function runSearch(overrides?: { app?: string; component?: string; host?: string; level?: string }) {
    setMoreError(null);
    const nextPath = `/api/logs?${buildParams(overrides).toString()}`;
    if (nextPath === queryPath) {
      reload();
    } else {
      setQueryPath(nextPath);
    }
  }

  async function loadMore(before: string) {
    setMoreError(null);
    // Same filters as the search on screen, so "Load more" never mixes in other lines.
    const params = new URLSearchParams(filterQs);
    params.set("before", before);
    const resp = await apiFetch(`/api/logs?${params.toString()}`);
    if (!resp.ok) {
      setMoreError(await readApiError(resp));
      return;
    }
    const pageData = (await resp.json()) as LogsResponse;
    setLines((prev) => [...prev, ...(pageData.lines ?? [])]);
    setNextBefore(pageData.next_before ?? null);
  }

  const activeError = error ?? moreError;

  return (
    <ViewFrame
      title="Logs"
      error={activeError ? `Log search failed: ${activeError}` : null}
      degraded={degraded}
      degradedWhat="log store"
    >
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <input
          type="search"
          aria-label="Search logs"
          placeholder="Search logs…"
          title='One word finds that whole word (fast). Several words, or words with - _ . find the text anywhere. Put text in "quotes" to find it inside longer words.'
          value={q}
          onChange={(e) => setQ(e.target.value)}
          style={{ flex: 1, minWidth: 200, padding: "6px 10px", border: "1px solid var(--line)", borderRadius: 4, background: "var(--panel)", color: "var(--text)" }}
        />
        <select
          aria-label="Log level"
          value={level}
          onChange={(e) => setLevel(e.target.value)}
          style={inputStyle}
        >
          <option value="">All levels</option>
          <option value="WARN">WARN+</option>
          <option value="ERROR">ERROR</option>
        </select>
        <button
          type="button"
          onClick={() => runSearch()}
          style={{ padding: "6px 12px", borderRadius: 4, border: "none", background: "var(--brand)", color: "#fff", cursor: "pointer" }}
        >
          Search
        </button>
        {canCreateAlert && <button
          type="button"
          onClick={() => navigate(`/alert-rules?kind=log&q=${encodeURIComponent(q)}`)}
          style={{ padding: "6px 12px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}
        >
          Create alert from this search
        </button>}
      </div>

      {facets.data && (
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
          {(facets.data.app ?? []).map(([val, cnt]) => (
            <button
              key={`app:${val}`}
              type="button"
              onClick={() => {
                setAppFilter(val);
                runSearch({ app: val });
              }}
              style={{ padding: "2px 8px", borderRadius: 999, border: "1px solid var(--line)", background: "var(--panel)", fontSize: 12, cursor: "pointer" }}
            >
              app:{val} ({cnt})
            </button>
          ))}
          {(facets.data.component ?? []).map(([val, cnt]) => (
            <button
              key={`comp:${val}`}
              type="button"
              onClick={() => {
                setComponentFilter(val);
                runSearch({ component: val });
              }}
              style={{ padding: "2px 8px", borderRadius: 999, border: "1px solid var(--line)", background: "var(--panel)", fontSize: 12, cursor: "pointer" }}
            >
              component:{val} ({cnt})
            </button>
          ))}
          {(facets.data.host ?? []).map(([val, cnt]) => (
            <button
              key={`host:${val}`}
              type="button"
              onClick={() => {
                setHostFilter(val);
                runSearch({ host: val });
              }}
              style={{ padding: "2px 8px", borderRadius: 999, border: "1px solid var(--line)", background: "var(--panel)", fontSize: 12, cursor: "pointer" }}
            >
              host:{val} ({cnt})
            </button>
          ))}
          {(facets.data.level ?? []).map(([val, cnt]) => (
            <button
              key={`level:${val}`}
              type="button"
              onClick={() => {
                setLevel(val);
                runSearch({ level: val });
              }}
              style={{ padding: "2px 8px", borderRadius: 999, border: "1px solid var(--line)", background: "var(--panel)", fontSize: 12, cursor: "pointer" }}
            >
              level:{val} ({cnt})
            </button>
          ))}
        </div>
      )}

      {(volume.data?.buckets?.length ?? 0) > 0 && (
        <div
          aria-label="Log volume"
          style={{ display: "flex", alignItems: "end", gap: 3, height: 44, padding: "6px 10px", background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 6 }}
        >
          {(() => {
            const buckets = volume.data?.buckets ?? [];
            const max = Math.max(1, ...buckets.map((b) => b.count ?? 0));
            return buckets.map((b, i) => (
              <div
                key={b.at ?? i}
                title={`${b.at ?? i}: ${b.count ?? 0}`}
                style={{
                  flex: 1,
                  height: `${Math.max(4, Math.round(((b.count ?? 0) / max) * 100))}%`,
                  background: "var(--brand)",
                  borderRadius: 2,
                }}
              />
            ));
          })()}
        </div>
      )}

      {loading && lines.length === 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <Skeleton width="100%" height={44} radius={6} />
          <Skeleton width="100%" height={28} />
          <Skeleton width="100%" height={28} />
          <Skeleton width="100%" height={28} />
        </div>
      )}

      {!loading && !activeError && lines.length === 0 && (
        <div style={{ color: "var(--muted)", fontSize: 13 }}>No log lines match this search.</div>
      )}

      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        {(["lines", "patterns", "query"] as const).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setLogTab(t)}
            style={{
              ...inputStyle,
              cursor: "pointer",
              fontWeight: logTab === t ? 700 : 500,
              background: logTab === t ? "var(--brand)" : "var(--panel)",
              color: logTab === t ? "var(--brand-ink)" : "var(--text)",
            }}
          >
            {t === "lines" ? "Log lines" : t === "patterns" ? "Patterns" : "Advanced query"}
          </button>
        ))}
        <button
          type="button"
          onClick={() => setTailOn((v) => !v)}
          style={{
            ...inputStyle,
            cursor: "pointer",
            borderColor: tailOn ? "var(--ok)" : "var(--line)",
            color: tailOn ? "var(--ok)" : "var(--text)",
          }}
        >
          {tailOn ? "Live tail: ON" : "Live tail: OFF"}
        </button>
        <input
          placeholder="Save search as…"
          value={saveName}
          onChange={(e) => setSaveName(e.target.value)}
          style={inputStyle}
        />
        <button type="button" onClick={() => void saveCurrentSearch()} style={{ ...inputStyle, cursor: "pointer" }}>
          Save search
        </button>
        {(savedApi.data?.searches ?? []).map((s) => (
          <span key={s.id} style={{ display: "inline-flex", gap: 4, alignItems: "center", fontSize: 12 }}>
            <button type="button" onClick={() => setQueryPath(`/api/logs?${s.query}`)} style={{ ...inputStyle, cursor: "pointer", fontSize: 11 }}>
              {s.name}
            </button>
            <button type="button" aria-label={`Delete ${s.name}`} onClick={() => void deleteSavedSearch(s.id)} style={{ background: "none", border: "none", color: "var(--muted)", cursor: "pointer" }}>
              ×
            </button>
          </span>
        ))}
      </div>

      {logTab === "patterns" && (
        <div className="kpi-card" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {(patternsApi.data?.patterns ?? []).length === 0 ? (
            <div style={{ fontSize: 13, color: "var(--muted)" }}>No log patterns clustered for this filter.</div>
          ) : (
            (patternsApi.data?.patterns ?? []).map((p, i) => (
              <div key={i} className="well-inset" style={{ padding: "6px 10px", display: "flex", justifyContent: "space-between", fontSize: 12 }}>
                <code>{p.template}</code>
                <strong>{p.count}</strong>
              </div>
            ))
          )}
        </div>
      )}

      {logTab === "query" && (
        <div className="kpi-card" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ display: "flex", gap: 8 }}>
            <input placeholder="Structured log query (e.g. level = 'ERROR')" value={advSql} onChange={(e) => setAdvSql(e.target.value)} style={{ ...inputStyle, flex: 1 }} />
            <button type="button" onClick={() => void runAdvancedQuery()} style={{ ...inputStyle, background: "var(--brand)", color: "var(--brand-ink)", border: "none", cursor: "pointer" }}>
              Run query
            </button>
          </div>
          {advRows && (
            <pre style={{ margin: 0, fontSize: 11, maxHeight: 220, overflow: "auto" }}>{JSON.stringify(advRows, null, 2)}</pre>
          )}
        </div>
      )}

      {contextLines && (
        <div className="kpi-card" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <strong style={{ fontSize: 13 }}>Log context (± lines)</strong>
            <button type="button" onClick={() => setContextLines(null)} style={{ ...inputStyle, cursor: "pointer", fontSize: 11 }}>Close</button>
          </div>
          {contextLines.map((cl, i) => (
            <div key={i} style={{ fontFamily: "monospace", fontSize: 11, color: "var(--muted)" }}>
              [{cl.at}] {cl.level}: {cl.message}
            </div>
          ))}
        </div>
      )}

      <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, overflow: "hidden" }}>
        {lines.map((l, idx) => (
          <div
            key={`${l.at}-${idx}`}
            onClick={() => void openContext(l)}
            style={{
              display: "grid",
              gridTemplateColumns: "180px 70px 140px 1fr",
              gap: 10,
              padding: "6px 10px",
              borderBottom: "1px solid var(--line)",
              fontSize: 12,
              fontFamily: "monospace",
              cursor: "pointer",
            }}
          >
            <span style={{ color: "var(--muted)" }}>{l.at}</span>
            <span style={{ color: LOG_LEVEL_COLOR[l.level] ?? "var(--text)", fontWeight: 700 }}>{l.level}</span>
            <span style={{ color: "var(--muted)" }}>{l.component || l.app}</span>
            <span>
              {l.late && typeof l.delay_s === "number" && (
                <span
                  style={{ ...badgeStyle, color: "var(--warn)" }}
                  title="This line reached SENTINEL well after its own time (agent backlog or clock drift)."
                >
                  arrived {lateLabel(l.delay_s)} late
                </span>
              )}
              {l.redacted && (
                <span style={{ ...badgeStyle, color: "var(--muted)" }} title="Secrets in this line were masked by the gateway.">
                  redacted
                </span>
              )}
              {l.message}
            </span>
          </div>
        ))}
      </div>

      {nextBefore && (
        <button
          type="button"
          onClick={() => void loadMore(nextBefore)}
          style={{ alignSelf: "flex-start", padding: "6px 12px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}
        >
          Load more
        </button>
      )}
    </ViewFrame>
  );
}
