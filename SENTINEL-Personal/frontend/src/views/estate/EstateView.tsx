import { useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Freshness } from "../../shared/Freshness";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { useSetSearchParam } from "../../shared/useSearchParam";
import { ViewFrame } from "../../shared/ViewFrame";

interface EstateAppNode {
  id: string;
  app: string;
  label: string;
  category?: string;
  region?: string;
  /** Regions the app runs in (emea/apac/amer), from its components and node groups. */
  regions?: string[];
  tier: number;
  status: HealthStatus;
  host_count: number;
}

interface EstateSharedNode {
  id: string;
  label: string;
  kind: string;
  region?: string | null;
  status: HealthStatus;
  /** Where the status comes from: check, derived, alert, problem, not_ready or none. */
  status_source?: string;
  status_reason?: string;
  apps_using: string[];
  app_count: number;
  problem_id?: string | null;
}

interface EstateLink {
  src: string;
  dst: string;
  kind: string;
  source?: string;
  stale?: boolean;
  problem_id?: string | null;
}

interface EstateGraphPayload {
  apps: EstateAppNode[];
  shared: EstateSharedNode[];
  links: EstateLink[];
  spof_threshold?: number;
  generated_at?: string;
  degraded?: boolean;
  degraded_reason?: string;
}

const WORST_ORDER: Record<string, number> = {
  critical: 0,
  warning: 1,
  no_data: 2,
  healthy: 3,
};

const APP_CATEGORY_GROUPS: Array<{ key: string; title: string; match: string[] }> = [
  { key: "scm", title: "SCM", match: ["scm"] },
  { key: "cicd", title: "CI/CD", match: ["ci_cd", "deploy"] },
  { key: "artifacts", title: "Artifacts & Quality", match: ["artifact_repository", "artifact_repo", "quality", "testing"] },
  { key: "security", title: "Security", match: ["security_scanner"] },
  { key: "internal", title: "Internal", match: ["internal"] },
];

const SHARED_KIND_GROUPS: Array<{ key: string; title: string; match: string[] }> = [
  { key: "edge", title: "Edge / Avi", match: ["avi", "avi_controller", "load_balancer"] },
  { key: "identity", title: "Identity (LDAP / SSO)", match: ["ldap", "sso"] },
  { key: "data", title: "Data (PG / NAS)", match: ["db_cluster", "postgres", "database", "nas_filer", "nas"] },
  { key: "k8s", title: "Kubernetes", match: ["k8s_cluster", "k8s"] },
];

function borderFor(status: string): string {
  if (status === "critical") return "var(--crit)";
  if (status === "warning") return "var(--warn)";
  if (status === "healthy") return "var(--ok)";
  return "var(--line)";
}

function sortWorstFirst<T extends { status: HealthStatus; label: string }>(items: T[]): T[] {
  return [...items].sort((a, b) => {
    const diff = (WORST_ORDER[a.status] ?? 9) - (WORST_ORDER[b.status] ?? 9);
    return diff !== 0 ? diff : a.label.localeCompare(b.label);
  });
}

/** Estate-wide dependency map (category-grouped Map mode & Matrix mode) with SPOF badges, region filter, and blast-radius inspector. */
export function EstateView({ compact = false }: { compact?: boolean }) {
  const { data, loading, error } = useApi<EstateGraphPayload>("/api/estate/graph");
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const setParam = useSetSearchParam(["map", "all"]);

  const mode = params.get("mode") === "matrix" ? "matrix" : "map";
  const regionFilter = (params.get("region") ?? "all").toLowerCase();
  const [showAllLines, setShowAllLines] = useState(false);
  const [hoveredApp, setHoveredApp] = useState<string | null>(null);
  const [selectedShared, setSelectedShared] = useState<EstateSharedNode | null>(null);

  const spofThreshold = data?.spof_threshold ?? 5;

  const filteredApps = useMemo(() => {
    const raw = data?.apps ?? [];
    if (regionFilter === "all") return sortWorstFirst(raw);
    return sortWorstFirst(
      raw.filter((a) => (a.regions ?? []).includes(regionFilter))
    );
  }, [data?.apps, regionFilter]);

  const filteredShared = useMemo(() => {
    const raw = data?.shared ?? [];
    if (regionFilter === "all") return sortWorstFirst(raw);
    return sortWorstFirst(
      // A shared item with no region (for example the corporate LDAP) serves every region.
      raw.filter((s) => !s.region || s.region.toLowerCase() === regionFilter)
    );
  }, [data?.shared, regionFilter]);

  const appById = useMemo(() => new Map(filteredApps.map((a) => [a.app, a])), [filteredApps]);

  const appGroups = useMemo(() => {
    const assigned = new Set<string>();
    const out: Array<{ title: string; items: EstateAppNode[] }> = [];
    for (const grp of APP_CATEGORY_GROUPS) {
      const items = filteredApps.filter((a) => grp.match.includes((a.category ?? "").toLowerCase()));
      items.forEach((i) => assigned.add(i.id));
      if (items.length > 0) out.push({ title: grp.title, items });
    }
    const other = filteredApps.filter((a) => !assigned.has(a.id));
    if (other.length > 0) out.push({ title: "Other", items: other });
    return out;
  }, [filteredApps]);

  const sharedGroups = useMemo(() => {
    const assigned = new Set<string>();
    const out: Array<{ title: string; items: EstateSharedNode[] }> = [];
    for (const grp of SHARED_KIND_GROUPS) {
      const items = filteredShared.filter((s) => grp.match.includes(s.kind.toLowerCase()));
      items.forEach((i) => assigned.add(i.id));
      if (items.length > 0) out.push({ title: grp.title, items });
    }
    const other = filteredShared.filter((s) => !assigned.has(s.id));
    if (other.length > 0) out.push({ title: "Other", items: other });
    return out;
  }, [filteredShared]);

  const visibleLinks = useMemo(() => {
    const links = data?.links ?? [];
    const visibleAppIds = new Set(filteredApps.map((a) => a.id));
    const visibleSharedIds = new Set(filteredShared.map((s) => s.id));
    return links.filter((lk) => {
      if (!visibleAppIds.has(lk.src)) return false;
      if (lk.dst.startsWith("shared/") && !visibleSharedIds.has(lk.dst)) return false;
      if (lk.dst.startsWith("app:") && !visibleAppIds.has(lk.dst)) return false;
      if (showAllLines) return true;
      if (lk.problem_id) return true;
      if (hoveredApp && (lk.src === hoveredApp || lk.dst === hoveredApp)) return true;
      return false;
    });
  }, [data?.links, filteredApps, filteredShared, showAllLines, hoveredApp]);

  const mapContent = (
    <div style={{ display: "grid", gridTemplateColumns: selectedShared ? "1.1fr 1fr 290px" : "1.1fr 1fr", gap: 16, alignItems: "start" }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        {appGroups.map((grp) => (
          <div key={grp.title} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", color: "var(--muted)" }}>
              {grp.title} ({grp.items.length})
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(210px, 1fr))", gap: 8 }}>
              {grp.items.map((a) => (
                <button
                  key={a.id}
                  type="button"
                  onMouseEnter={() => setHoveredApp(a.id)}
                  onMouseLeave={() => setHoveredApp((cur) => (cur === a.id ? null : cur))}
                  onClick={() => navigate(`/apps/${encodeURIComponent(a.app)}?tab=map`)}
                  style={{
                    textAlign: "left",
                    padding: "8px 10px",
                    borderRadius: 7,
                    border: `1.5px solid ${borderFor(a.status)}`,
                    background: "var(--panel)",
                    color: "var(--text)",
                    cursor: "pointer",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                  }}
                >
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 700, fontSize: 12.5, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {a.label}
                    </div>
                    <div style={{ fontSize: 11, color: "var(--muted)" }}>{a.host_count} hosts</div>
                  </div>
                  <StatusPill status={a.status} />
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        {sharedGroups.map((grp) => (
          <div key={grp.title} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", color: "var(--muted)" }}>
              {grp.title} ({grp.items.length})
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(210px, 1fr))", gap: 8 }}>
              {grp.items.map((s) => {
                const shortId = s.id.replace(/^shared\//, "");
                const isSpof = s.app_count >= spofThreshold;
                const hasCritLink = Boolean(s.problem_id);
                const effStatus = hasCritLink ? "critical" : s.status;
                return (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => setSelectedShared(s)}
                    style={{
                      textAlign: "left",
                      padding: "8px 10px",
                      borderRadius: 7,
                      border: `1.5px solid ${borderFor(effStatus)}`,
                      background: "var(--panel)",
                      color: "var(--text)",
                      cursor: "pointer",
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 8,
                    }}
                  >
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: 700, fontSize: 12.5, display: "flex", alignItems: "center", gap: 6 }}>
                        <span>{s.label}</span>
                        {isSpof && (
                          <span style={{ fontSize: 9.5, padding: "1px 5px", borderRadius: 999, border: "1px solid var(--warn)", color: "var(--warn)", fontWeight: 700 }}>
                            SPOF
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: 11, color: "var(--muted)" }}>
                        {shortId} · {s.kind} · {s.app_count} apps
                      </div>
                      {s.status_reason && (
                        <div style={{ fontSize: 10.5, color: "var(--muted)", fontStyle: "italic" }}>
                          Status: {s.status_reason}
                        </div>
                      )}
                    </div>
                    <StatusPill status={effStatus} />
                  </button>
                );
              })}
            </div>
          </div>
        ))}

        {visibleLinks.length > 0 && (
          <div data-testid="estate-active-links" style={{ border: "1px solid var(--line)", borderRadius: 8, padding: 10, background: "var(--panel)" }}>
            <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", color: "var(--muted)", marginBottom: 6 }}>
              Active / Highlighted Links ({visibleLinks.length})
            </div>
            <svg width="100%" height={Math.min(180, visibleLinks.length * 18 + 12)} aria-label="Estate links">
              {visibleLinks.slice(0, 10).map((lk, idx) => (
                <g key={`${lk.src}-${lk.dst}-${idx}`}>
                  <line
                    x1={10}
                    y1={12 + idx * 18}
                    x2={140}
                    y2={12 + idx * 18}
                    stroke={lk.problem_id ? "var(--crit)" : "var(--brand)"}
                    strokeWidth={lk.problem_id ? 2 : 1.4}
                    strokeDasharray={lk.source && lk.source !== "yaml" ? "4,3" : undefined}
                    opacity={lk.stale ? 0.45 : 0.9}
                  />
                  <text x={148} y={16 + idx * 18} fill="var(--text)" fontSize={11}>
                    {lk.src.replace(/^app:/, "")} → {lk.dst.replace(/^shared\//, "")}
                  </text>
                </g>
              ))}
            </svg>
          </div>
        )}
      </div>

      {selectedShared && (
        <aside
          data-testid="shared-blast-panel"
          style={{
            border: "1px solid var(--line)",
            borderRadius: 8,
            padding: 14,
            background: "var(--panel)",
            display: "flex",
            flexDirection: "column",
            gap: 10,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <strong style={{ fontSize: 14 }}>{selectedShared.label}</strong>
            <button
              type="button"
              onClick={() => setSelectedShared(null)}
              style={{ border: "1px solid var(--line)", borderRadius: 4, background: "transparent", color: "var(--muted)", padding: "2px 7px", cursor: "pointer", fontSize: 11 }}
            >
              Close
            </button>
          </div>
          <div style={{ fontSize: 12, color: "var(--muted)" }}>
            {selectedShared.id} · {selectedShared.kind} · Blast radius: {selectedShared.app_count} apps
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {selectedShared.apps_using.map((aid) => {
              const a = appById.get(aid);
              return (
                <button
                  key={aid}
                  type="button"
                  onClick={() => navigate(`/apps/${encodeURIComponent(aid)}?tab=map`)}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    padding: "6px 8px",
                    borderRadius: 6,
                    border: "1px solid var(--line)",
                    background: "var(--bg)",
                    color: "var(--text)",
                    cursor: "pointer",
                    fontSize: 12,
                  }}
                >
                  <span>{a?.label ?? aid}</span>
                  <StatusPill status={a?.status ?? "no_data"} />
                </button>
              );
            })}
          </div>
        </aside>
      )}
    </div>
  );

  const matrixContent = (
    <div style={{ overflowX: "auto", border: "1px solid var(--line)", borderRadius: 8, background: "var(--panel)" }}>
      <table data-testid="estate-matrix" style={{ width: "100%", borderCollapse: "collapse", fontSize: 11.5 }}>
        <thead>
          <tr>
            <th style={{ textAlign: "left", padding: "8px 10px", borderBottom: "1px solid var(--line)" }}>App \ Shared</th>
            {filteredShared.map((s) => (
              <th key={s.id} style={{ padding: "6px 8px", borderBottom: "1px solid var(--line)", whiteSpace: "nowrap" }}>
                {s.id.replace(/^shared\//, "")}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {filteredApps.map((a) => (
            <tr key={a.id}>
              <td style={{ padding: "6px 10px", borderBottom: "1px solid var(--line)", fontWeight: 600, whiteSpace: "nowrap" }}>
                <span style={{ display: "inline-flex", gap: 8, alignItems: "center" }}>
                  {a.label} <StatusPill status={a.status} />
                </span>
              </td>
              {filteredShared.map((s) => {
                const used = s.apps_using.includes(a.app);
                // The cell shows the shared item's own status; the app's status is on the row.
                const cellStatus = used ? s.status : null;
                const tip = used
                  ? `${a.label} uses ${s.label}. Shared item: ${s.status.replace("_", " ")}${s.status_reason ? ` (${s.status_reason})` : ""}. App: ${a.status.replace("_", " ")}.`
                  : "";
                return (
                  <td key={s.id} style={{ textAlign: "center", padding: 4, borderBottom: "1px solid var(--line)" }}>
                    {used && cellStatus ? (
                      <button
                        type="button"
                        aria-label={`${a.app} -> ${s.id} (${cellStatus})`}
                        title={tip}
                        onClick={() => navigate(`/apps/${encodeURIComponent(a.app)}?tab=map&select=${encodeURIComponent(s.id)}`)}
                        style={{
                          width: 18,
                          height: 18,
                          borderRadius: 4,
                          border: `1px solid ${borderFor(cellStatus)}`,
                          background: borderFor(cellStatus),
                          cursor: "pointer",
                        }}
                      />
                    ) : (
                      ""
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );

  if (compact) return mapContent;

  return (
    <ViewFrame
      title="Estate map"
      loading={loading && !data}
      error={error}
      actions={
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <Freshness updatedAt={data?.generated_at} degraded={data?.degraded} />
          <div style={{ display: "inline-flex", gap: 4 }}>
            {(["all", "emea", "apac", "amer"] as const).map((reg) => (
              <button
                key={reg}
                type="button"
                onClick={() => setParam("region", reg === "all" ? null : reg)}
                style={{
                  padding: "4px 8px",
                  borderRadius: 5,
                  border: `1px solid ${regionFilter === reg ? "var(--brand)" : "var(--line)"}`,
                  background: regionFilter === reg ? "color-mix(in srgb, var(--brand) 14%, transparent)" : "var(--panel)",
                  color: regionFilter === reg ? "var(--brand)" : "var(--text)",
                  fontSize: 11.5,
                  fontWeight: 600,
                  cursor: "pointer",
                  textTransform: "uppercase",
                }}
              >
                {reg}
              </button>
            ))}
          </div>
          <div style={{ display: "inline-flex", gap: 4 }}>
            <button
              type="button"
              onClick={() => setParam("mode", null)}
              style={{
                padding: "4px 9px",
                borderRadius: 5,
                border: `1px solid ${mode === "map" ? "var(--brand)" : "var(--line)"}`,
                background: mode === "map" ? "color-mix(in srgb, var(--brand) 14%, transparent)" : "var(--panel)",
                color: mode === "map" ? "var(--brand)" : "var(--text)",
                fontSize: 12,
                fontWeight: 600,
                cursor: "pointer",
              }}
            >
              Map
            </button>
            <button
              type="button"
              onClick={() => setParam("mode", "matrix")}
              style={{
                padding: "4px 9px",
                borderRadius: 5,
                border: `1px solid ${mode === "matrix" ? "var(--brand)" : "var(--line)"}`,
                background: mode === "matrix" ? "color-mix(in srgb, var(--brand) 14%, transparent)" : "var(--panel)",
                color: mode === "matrix" ? "var(--brand)" : "var(--text)",
                fontSize: 12,
                fontWeight: 600,
                cursor: "pointer",
              }}
            >
              Matrix
            </button>
          </div>
          {mode === "map" && (
            <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 12, cursor: "pointer" }}>
              <input type="checkbox" checked={showAllLines} onChange={(e) => setShowAllLines(e.target.checked)} />
              Show all lines
            </label>
          )}
        </div>
      }
    >
      {data?.degraded && (
        <div
          role="status"
          style={{
            padding: "8px 12px",
            borderRadius: 6,
            border: "1px solid var(--warn)",
            background: "var(--panel)",
            color: "var(--warn)",
            fontSize: 13,
            fontWeight: 600,
          }}
        >
          Live status unavailable, showing topology only
        </div>
      )}

      <div data-testid="estate-legend" style={{ display: "flex", gap: 14, fontSize: 11.5, color: "var(--muted)", flexWrap: "wrap" }}>
        <span>Solid = from YAML</span>
        <span>Dashed = discovered</span>
        <span style={{ color: "var(--crit)" }}>Red = problem path</span>
        <span style={{ opacity: 0.6 }}>Faded = stale</span>
      </div>

      {mode === "matrix" ? matrixContent : mapContent}
    </ViewFrame>
  );
}
