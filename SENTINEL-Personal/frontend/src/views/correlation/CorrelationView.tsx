import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { nodePath } from "../../shared/EntityLink";
import { Tile } from "../../shared/Tile";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { RISKS_PATH, RiskList, type RisksResponse } from "./RiskList";
import { VerdictPanel } from "./VerdictPanel";
import { formatTime } from "../../shared/time";

interface ProblemSummary {
  id: string;
  status: string;
  root: string;
  layer: string;
  confidence: number;
  affected_apps: string[];
  at_risk_apps: string[];
  started_at: string;
}

type Role = "root" | "affected" | "suspect" | "at_risk" | "context";

interface ChainNode {
  id: string;
  kind: string;
  label: string;
  app: string | null;
  layer: number;
  role: Role;
  declared: boolean;
  hidden_hosts: number;
}

interface ChainLink {
  from: string;
  to: string;
  kind: string;
  source: string;
  last_seen: string | null;
}

interface Candidate {
  rank: number;
  id: string;
  label: string;
  kind: string | null;
  score: number;
  reasons: string[];
  is_root: boolean;
}

interface TimelineEvent {
  at: string | null;
  kind: "alert" | "change" | "host_change";
  item: string;
  alert_id?: string;
  title: string;
  detail: string;
  ended_at?: string | null;
  likely_trigger?: boolean;
}

interface BlastItem {
  app: string;
  name: string;
  via: string[];
}

export interface CorrelationResponse {
  problem: ProblemSummary & {
    likely_change: string | null;
    affected_components: string[];
    folded_alerts: number;
    verdict: string | null;
    actual_root: string | null;
  };
  chain: { layers: string[]; nodes: ChainNode[]; links: ChainLink[] };
  candidates: Candidate[];
  timeline: TimelineEvent[];
  blast_radius: BlastItem[];
}

const ROLE_STYLE: Record<Role, { border: string; background: string; color: string; label: string }> = {
  root: { border: "2px solid var(--crit)", background: "var(--crit)", color: "var(--crit-ink)", label: "Root cause" },
  suspect: { border: "2px dashed var(--crit)", background: "var(--panel-solid)", color: "var(--text)", label: "Suspect (no alert)" },
  affected: { border: "2px solid var(--warn)", background: "var(--panel-solid)", color: "var(--text)", label: "Alerting" },
  at_risk: { border: "2px dashed var(--warn)", background: "var(--panel-solid)", color: "var(--text)", label: "At risk" },
  context: { border: "1px solid var(--line)", background: "var(--panel-solid)", color: "var(--muted)", label: "Context" },
};

const KIND_LABEL: Record<string, string> = {
  app: "app",
  component: "component",
  group: "server group",
  host: "server",
  avi: "Avi VIP",
  nas: "NAS export",
  shared: "shared",
};

const EVENT_COLOR: Record<TimelineEvent["kind"], string> = {
  alert: "var(--crit)",
  change: "var(--brand)",
  host_change: "var(--warn)",
};

const EVENT_LABEL: Record<TimelineEvent["kind"], string> = {
  alert: "Alert",
  change: "Change",
  host_change: "File change",
};

function minutesFrom(start: string, at: string | null): string {
  if (!at) return "";
  const diff = Math.round((new Date(at).getTime() - new Date(start).getTime()) / 60000);
  if (diff === 0) return "at start";
  return diff > 0 ? `+${diff} min` : `${diff} min`;
}

function appName(id: string): string {
  return id.startsWith("app:") ? id.slice(4) : id;
}

/** Problem picker: open problems first, as /api/problems returns them. */
function ProblemList({ problems, selected, onSelect }: { problems: ProblemSummary[]; selected: string | null; onSelect: (id: string) => void }) {
  return (
    <nav aria-label="Problems" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      {problems.map((p) => {
        const active = p.id === selected;
        return (
          <button
            key={p.id}
            type="button"
            aria-pressed={active}
            onClick={() => onSelect(p.id)}
            style={{
              textAlign: "left",
              padding: "8px 10px",
              borderRadius: 6,
              border: `1px solid ${active ? "var(--brand)" : "var(--line)"}`,
              background: active ? "var(--brand)" : "var(--panel-solid)",
              color: active ? "var(--brand-ink)" : "var(--text)",
              cursor: "pointer",
            }}
          >
            <div style={{ fontSize: 13, fontWeight: 600, overflowWrap: "anywhere" }}>{p.root}</div>
            <div style={{ fontSize: 11, opacity: 0.85 }}>
              {p.status === "open" ? "Open" : "Closed"} · {p.layer} · {formatTime(p.started_at, "short")}
            </div>
            <div style={{ fontSize: 11, opacity: 0.85 }}>
              {p.affected_apps.length} affected, {p.at_risk_apps.length} at risk
            </div>
          </button>
        );
      })}
    </nav>
  );
}

/** Four-layer chain (apps, components, infrastructure, shared) with links drawn between the boxes. */
export function ChainDiagram({ chain }: { chain: CorrelationResponse["chain"] }) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const nodeRefs = useRef<Map<string, HTMLDivElement>>(new Map());
  const [paths, setPaths] = useState<{ key: string; d: string; dashed: boolean }[]>([]);

  useLayoutEffect(() => {
    const wrap = wrapRef.current;
    if (!wrap) return;
    const draw = () => {
      const box = wrap.getBoundingClientRect();
      const out: { key: string; d: string; dashed: boolean }[] = [];
      for (const ln of chain.links) {
        const a = nodeRefs.current.get(ln.from);
        const b = nodeRefs.current.get(ln.to);
        if (!a || !b) continue;
        const ra = a.getBoundingClientRect();
        const rb = b.getBoundingClientRect();
        if (ra.width === 0 || rb.width === 0) continue;
        const leftToRight = ra.left <= rb.left;
        const x1 = (leftToRight ? ra.right : ra.left) - box.left;
        const x2 = (leftToRight ? rb.left : rb.right) - box.left;
        const y1 = ra.top + ra.height / 2 - box.top;
        const y2 = rb.top + rb.height / 2 - box.top;
        const mx = (x1 + x2) / 2;
        out.push({ key: `${ln.from}>${ln.to}`, d: `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`, dashed: ln.source !== "yaml" && ln.source !== "hosts_file" });
      }
      setPaths(out);
    };
    draw();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(draw);
    ro.observe(wrap);
    return () => ro.disconnect();
  }, [chain]);

  const columns = chain.layers.map((name, i) => ({ name, nodes: chain.nodes.filter((n) => n.layer === i) }));

  return (
    <div>
      <div ref={wrapRef} style={{ position: "relative", overflowX: "auto" }}>
        <svg aria-hidden="true" style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none" }}>
          {paths.map((p) => (
            <path key={p.key} d={p.d} fill="none" stroke="var(--muted)" strokeOpacity={0.55} strokeWidth={1.2} strokeDasharray={p.dashed ? "4 3" : undefined} />
          ))}
        </svg>
        <div style={{ display: "grid", gridTemplateColumns: `repeat(${columns.length}, minmax(150px, 1fr))`, gap: 36, position: "relative" }}>
          {columns.map((col) => (
            <div key={col.name} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <div style={{ fontSize: 12, fontWeight: 600, color: "var(--muted)" }}>{col.name}</div>
              {col.nodes.length === 0 && <div style={{ fontSize: 12, color: "var(--muted)" }}>None involved</div>}
              {col.nodes.map((n) => {
                const st = ROLE_STYLE[n.role];
                const to = nodePath(n.id);
                const inner = (
                  <>
                    <div style={{ fontWeight: n.role === "context" ? 400 : 600, overflowWrap: "anywhere" }}>{n.label}</div>
                    <div style={{ fontSize: 11, opacity: 0.8 }}>
                      {KIND_LABEL[n.kind] ?? n.kind}
                      {n.app && n.kind !== "app" ? ` · ${n.app}` : ""}
                      {!n.declared ? " · not in inventory" : ""}
                      {n.hidden_hosts > 0 ? ` · +${n.hidden_hosts} more servers` : ""}
                    </div>
                  </>
                );
                return (
                  <div
                    key={n.id}
                    ref={(el) => {
                      if (el) nodeRefs.current.set(n.id, el);
                      else nodeRefs.current.delete(n.id);
                    }}
                    data-role={n.role}
                    title={`${KIND_LABEL[n.kind] ?? n.kind}: ${n.id}`}
                    style={{ border: st.border, background: st.background, color: st.color, borderRadius: 6, padding: "6px 8px", fontSize: 12 }}
                  >
                    {to ? (
                      <Link to={to} style={{ color: "inherit", textDecoration: "none", display: "block" }}>
                        {inner}
                      </Link>
                    ) : (
                      inner
                    )}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>
      <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginTop: 10, fontSize: 11, color: "var(--muted)" }}>
        {(Object.keys(ROLE_STYLE) as Role[]).map((r) => (
          <span key={r} style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
            <span style={{ width: 12, height: 10, borderRadius: 2, border: ROLE_STYLE[r].border, background: r === "root" ? "var(--crit)" : "transparent" }} />
            {ROLE_STYLE[r].label}
          </span>
        ))}
        <span>Dashed line = discovered by SENTINEL (for example Avi pool members)</span>
      </div>
    </div>
  );
}

function Candidates({ items }: { items: Candidate[] }) {
  const top = Math.max(1, ...items.map((c) => c.score));
  return (
    <ol style={{ margin: 0, paddingLeft: 18, display: "flex", flexDirection: "column", gap: 10 }}>
      {items.map((c) => {
        const to = nodePath(c.id);
        return (
          <li key={`${c.rank}-${c.id}`} style={{ fontSize: 13 }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
              <strong style={{ overflowWrap: "anywhere" }}>
                {to ? (
                  <Link to={to} style={{ color: "var(--brand)" }}>
                    {c.label}
                  </Link>
                ) : (
                  c.label
                )}
                {c.is_root ? " (chosen root)" : ""}
              </strong>
              <span style={{ fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}>{c.score.toFixed(1)} pts</span>
            </div>
            <div aria-hidden="true" style={{ height: 6, borderRadius: 3, background: "var(--line)", margin: "4px 0" }}>
              <div style={{ width: `${(Math.max(0, c.score) / top) * 100}%`, height: "100%", borderRadius: 3, background: c.is_root ? "var(--crit)" : "var(--muted)" }} />
            </div>
            <ul style={{ margin: 0, paddingLeft: 16, color: "var(--muted)", fontSize: 12 }}>
              {c.reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          </li>
        );
      })}
    </ol>
  );
}

function Timeline({ start, events }: { start: string; events: TimelineEvent[] }) {
  return (
    <ol style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 8 }}>
      {events.map((e, i) => {
        const titleTo =
          e.kind === "change"
            ? `/changes?q=${encodeURIComponent(e.title)}`
            : e.kind === "alert" && e.alert_id
              ? `/alerts?id=${encodeURIComponent(e.alert_id)}`
              : null;
        const itemTo =
          e.kind === "host_change" ? `/hosts/${encodeURIComponent(e.item)}` : nodePath(e.item);
        return (
          <li key={`${e.kind}-${e.title}-${i}`} style={{ display: "grid", gridTemplateColumns: "76px 84px 1fr", gap: 8, fontSize: 12, alignItems: "baseline" }}>
            <span style={{ fontVariantNumeric: "tabular-nums", color: "var(--muted)", whiteSpace: "nowrap" }} title={e.at ? formatTime(e.at, "full") : ""}>
              {minutesFrom(start, e.at)}
            </span>
            <span style={{ color: EVENT_COLOR[e.kind], fontWeight: 600 }}>{EVENT_LABEL[e.kind]}</span>
            <span style={{ overflowWrap: "anywhere" }}>
              <strong>
                {titleTo ? (
                  <Link to={titleTo} style={{ color: "var(--brand)" }}>
                    {e.title}
                  </Link>
                ) : (
                  e.title
                )}
              </strong>{" "}
              on{" "}
              {itemTo ? (
                <Link to={itemTo} style={{ color: "var(--brand)" }}>
                  {e.item}
                </Link>
              ) : (
                e.item
              )}
              : {e.detail}
              {e.likely_trigger ? " (likely trigger)" : ""}
              {e.kind === "alert" && e.ended_at ? ", cleared" : ""}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function BlastRadius({ items, atRisk }: { items: BlastItem[]; atRisk: string[] }) {
  const listed = new Set(items.map((i) => i.app));
  const extra = atRisk.map(appName).filter((a) => !listed.has(a));
  return (
    <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13, display: "flex", flexDirection: "column", gap: 4 }}>
      {items.map((b) => (
        <li key={b.app}>
          <strong>
            <Link to={`/apps/${encodeURIComponent(b.app)}`} style={{ color: "var(--brand)" }}>
              {b.name}
            </Link>
          </strong>{" "}
          <span style={{ color: "var(--muted)" }}>
            shares{" "}
            {b.via.map((v, idx) => {
              const vTo = nodePath(v);
              return (
                <span key={v}>
                  {idx > 0 && ", "}
                  {vTo ? (
                    <Link to={vTo} style={{ color: "var(--brand)" }}>
                      {v}
                    </Link>
                  ) : (
                    v
                  )}
                </span>
              );
            })}
          </span>
        </li>
      ))}
      {extra.map((a) => (
        <li key={a}>
          <strong>
            <Link to={`/apps/${encodeURIComponent(a)}`} style={{ color: "var(--brand)" }}>
              {a}
            </Link>
          </strong>{" "}
          <span style={{ color: "var(--muted)" }}>depends on the root</span>
        </li>
      ))}
    </ul>
  );
}

function Tabs({ tab, onTab }: { tab: string; onTab: (t: string) => void }) {
  const items = [
    ["problems", "Problems"],
    ["risks", "At risk"],
  ];
  return (
    <div role="tablist" aria-label="Correlation" style={{ display: "flex", gap: 6, marginBottom: 12 }}>
      {items.map(([id, label]) => (
        <button
          key={id}
          role="tab"
          type="button"
          aria-selected={tab === id}
          onClick={() => onTab(id)}
          style={{
            padding: "6px 14px",
            borderRadius: 6,
            border: `1px solid ${tab === id ? "var(--brand)" : "var(--line)"}`,
            background: tab === id ? "var(--brand)" : "var(--panel-solid)",
            color: tab === id ? "var(--brand-ink)" : "var(--text)",
            cursor: "pointer",
          }}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

/** What may break next: capacity running out, expiring certificates and licences, planned changes on shared items, single points of failure. */
function RisksTab() {
  const risks = useApi<RisksResponse>(RISKS_PATH);
  return (
    <Tile
      title="What may break next"
      state={risks}
      minHeight={160}
      sources={["host_agents", "packs", "servicenow", "avi_members"]}
      empty="Nothing is close to breaking: no capacity running out within 3 days, nothing expiring within 14 days, no planned change on a shared item in the next 72 hours and no single point of failure found"
      isEmpty={(d) => !(d.items ?? []).length}
    >
      {(d) => (
        <>
          {d.unavailable.length > 0 && (
            <div role="note" style={{ fontSize: 12, color: "var(--warn)", marginBottom: 8 }}>
              Not checked right now: {d.unavailable.join(", ")} (store not reachable)
            </div>
          )}
          <RiskList items={d.items} />
        </>
      )}
    </Tile>
  );
}

/** Correlation: how a problem runs from apps through components down to servers, VIPs, NAS and shared services, and why SENTINEL picked its root. */
export function CorrelationView() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "risks" ? "risks" : "problems";
  // Keep the other query values (this view also sits inside Problems as ?view=map).
  const setTab = (t: string) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (t === "risks") next.set("tab", "risks");
      else next.delete("tab");
      return next;
    });
  return (
    <ViewFrame title="Correlation">
      <Tabs tab={tab} onTab={setTab} />
      {tab === "risks" ? <RisksTab /> : <ProblemsTab />}
    </ViewFrame>
  );
}

function ProblemsTab() {
  const list = useApi<{ problems?: ProblemSummary[] }>("/api/problems");
  const problems = list.data?.problems ?? [];
  const [params, setParams] = useSearchParams();
  const firstId = problems[0]?.id ?? null;
  const selected = params.get("problem") ?? firstId;
  const detail = useApi<CorrelationResponse>(selected ? `/api/correlation/${encodeURIComponent(selected)}` : null);

  // Keep the first problem in the URL so the page can be shared.
  useEffect(() => {
    if (!params.get("problem") && firstId) {
      setParams({ problem: firstId }, { replace: true });
    }
  }, [params, firstId, setParams]);

  const select = (id: string) => setParams({ problem: id });
  const p = detail.data?.problem;

  return (
    <>
      {list.error && (
        <div role="alert" style={{ color: "var(--crit)", fontSize: 13, marginBottom: 8 }}>
          {list.error}
        </div>
      )}
      <div style={{ display: "grid", gridTemplateColumns: "minmax(200px, 260px) minmax(0, 1fr)", gap: 14, alignItems: "start" }}>
        <Tile title="Problems" state={list} minHeight={160} empty="No problems in the last 30 days" isEmpty={(d) => !(d.problems ?? []).length}>
          {() => <ProblemList problems={problems} selected={selected} onSelect={select} />}
        </Tile>
        <div style={{ display: "flex", flexDirection: "column", gap: 14, minWidth: 0 }}>
          {selected === null && !list.loading && (
            <div style={{ fontSize: 13, color: "var(--muted)" }}>When SENTINEL groups alerts into a problem, its chain from apps down to infrastructure shows here.</div>
          )}
          {selected !== null && (
            <>
              <Tile title="Summary" state={detail} minHeight={60}>
                {() =>
                  p && (
                    <div style={{ display: "flex", flexWrap: "wrap", gap: "6px 22px", fontSize: 13 }}>
                      <span>
                        Root:{" "}
                        <strong>
                          {nodePath(p.root) ? (
                            <Link to={nodePath(p.root)!} style={{ color: "var(--brand)" }}>
                              {p.root}
                            </Link>
                          ) : (
                            p.root
                          )}
                        </strong>{" "}
                        ({p.layer})
                      </span>
                      <span>Confidence: {Math.round(p.confidence * 100)}%</span>
                      <span>Started: {formatTime(p.started_at, "full")}</span>
                      <span>Alerts folded: {p.folded_alerts}</span>
                      {p.likely_change && (
                        <span>
                          Likely change:{" "}
                          <Link to={`/changes?q=${encodeURIComponent(p.likely_change)}`} style={{ color: "var(--brand)" }}>
                            {p.likely_change}
                          </Link>
                        </span>
                      )}
                      <span>
                        Affected:{" "}
                        {p.affected_apps.length > 0
                          ? p.affected_apps.map((raw, idx) => {
                              const name = appName(raw);
                              return (
                                <span key={raw}>
                                  {idx > 0 && ", "}
                                  <Link to={`/apps/${encodeURIComponent(name)}`} style={{ color: "var(--brand)" }}>
                                    {name}
                                  </Link>
                                </span>
                              );
                            })
                          : "none"}
                      </span>
                      <span>
                        At risk:{" "}
                        {p.at_risk_apps.length > 0
                          ? p.at_risk_apps.map((raw, idx) => {
                              const name = appName(raw);
                              return (
                                <span key={raw}>
                                  {idx > 0 && ", "}
                                  <Link to={`/apps/${encodeURIComponent(name)}`} style={{ color: "var(--brand)" }}>
                                    {name}
                                  </Link>
                                </span>
                              );
                            })
                          : "none"}
                      </span>
                    </div>
                  )
                }
              </Tile>
              <Tile title="Was the root right?" state={detail} minHeight={36}>
                {(d) => (
                  <VerdictPanel
                    key={d.problem.id}
                    problemId={d.problem.id}
                    verdict={d.problem.verdict}
                    actualRoot={d.problem.actual_root}
                    choices={Array.from(new Set([...d.candidates.map((c) => c.id), ...d.problem.affected_components, ...d.chain.nodes.map((n) => n.id)]))}
                    onSaved={() => {
                      detail.reload();
                      list.reload();
                    }}
                  />
                )}
              </Tile>
              <Tile title="Chain: apps to infrastructure" state={detail} minHeight={220} empty="This problem's items are not in the inventory" isEmpty={(d) => d.chain.nodes.length === 0}>
                {(d) => <ChainDiagram chain={d.chain} />}
              </Tile>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 14 }}>
                <Tile title="Why this root" state={detail} minHeight={140} empty="No candidates recorded" isEmpty={(d) => d.candidates.length === 0}>
                  {(d) => <Candidates items={d.candidates} />}
                </Tile>
                <Tile title="Timeline" state={detail} minHeight={140} empty="No alerts or changes found for this problem" isEmpty={(d) => d.timeline.length === 0}>
                  {(d) => <Timeline start={d.problem.started_at} events={d.timeline} />}
                </Tile>
                <Tile
                  title="Blast radius"
                  state={detail}
                  minHeight={100}
                  empty="No other app shares this root"
                  isEmpty={(d) => d.blast_radius.length === 0 && d.problem.at_risk_apps.length === 0}
                >
                  {(d) => <BlastRadius items={d.blast_radius} atRisk={d.problem.at_risk_apps} />}
                </Tile>
              </div>
            </>
          )}
        </div>
      </div>
    </>
  );
}
