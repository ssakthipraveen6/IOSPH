import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { Freshness } from "../../shared/Freshness";
import { MapCanvas, type MapLink, type MapNode } from "../../shared/MapCanvas";
import { WhatChangedPanel } from "../../shared/WhatChangedPanel";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { useSetSearchParam } from "../../shared/useSearchParam";
import { ViewFrame } from "../../shared/ViewFrame";
import { VerdictPanel } from "./VerdictPanel";
import { labelFor } from "../../shared/labels";

interface AppSummaryItem {
  app: string;
  name: string;
  status: HealthStatus;
}

interface CorrelationByAppPayload {
  app: string;
  status: HealthStatus;
  role: string;
  problems: Array<{
    id: string;
    title: string;
    role: string;
    alerts: number;
    apps: string[];
    confidence: number;
  }>;
  chain: {
    nodes: Array<{ id: string }>;
  } | null;
  timeline: Array<{ at: string; kind: string; text: string }>;
  candidates: Array<{ rank: number; id: string; label: string; score: number; reasons: string[] }>;
  linked_apps: Array<{ shared: string; apps: string[] }>;
  causes?: Array<{ id: string; label: string; kind: "component" | "host"; status: string }>;
  alerts?: Array<{
    id: string;
    rule_id: string;
    component_id: string;
    severity: string;
    started_at: string;
    last_value: number | null;
  }>;
  generated_at?: string;
}

interface AppMapPayload {
  layers: string[];
  nodes: MapNode[];
  links: MapLink[];
}

const WORST_RANK: Record<string, number> = {
  critical: 0,
  warning: 1,
  no_data: 2,
  healthy: 3,
};

/** Correlation by app: app tab strip sorted worst-first with highlighted map, problems, linked apps, timeline, and verdict. */
export function CorrelationByAppView() {
  const [params] = useSearchParams();
  const setParam = useSetSearchParam();
  const appsApi = useApi<{ apps?: AppSummaryItem[] }>("/api/apps");

  const sortedApps = useMemo(() => {
    return [...(appsApi.data?.apps ?? [])].sort((a, b) => {
      const d = (WORST_RANK[a.status] ?? 9) - (WORST_RANK[b.status] ?? 9);
      return d !== 0 ? d : a.name.localeCompare(b.name);
    });
  }, [appsApi.data?.apps]);

  const requestedApp = params.get("app") ?? "";
  const activeApp = (requestedApp && sortedApps.some((a) => a.app === requestedApp) ? requestedApp : sortedApps[0]?.app) ?? "";

  const corrApi = useApi<CorrelationByAppPayload>(
    activeApp ? `/api/correlation/by-app/${encodeURIComponent(activeApp)}` : null
  );
  const mapApi = useApi<AppMapPayload>(
    activeApp ? `/api/apps/${encodeURIComponent(activeApp)}/map?at=now` : null
  );

  const highlight = useMemo(() => {
    const ids = corrApi.data?.chain?.nodes?.map((n) => n.id) ?? [];
    if (ids.length > 0) return new Set(ids);
    // No problem chain: light up the components and hosts that make the app unhealthy.
    const causeIds = (corrApi.data?.causes ?? []).map((c) => c.id);
    return causeIds.length > 0 ? new Set(causeIds) : null;
  }, [corrApi.data?.chain, corrApi.data?.causes]);

  const corr = corrApi.data;
  const primaryProblemId = corr?.problems?.[0]?.id;

  const { mergedNodes, mergedLinks } = useMemo(() => {
    const baseNodes = mapApi.data?.nodes ?? [];
    const baseLinks = mapApi.data?.links ?? [];
    if (!corr?.linked_apps?.length || baseNodes.length === 0) {
      return { mergedNodes: baseNodes, mergedLinks: baseLinks };
    }
    const statusByApp = new Map(sortedApps.map((a) => [a.app, a.status]));
    const nodeIds = new Set(baseNodes.map((n) => n.id));
    const linkKeys = new Set(baseLinks.map((l) => `${l.src}->${l.dst}`));
    const extraNodes: MapNode[] = [];
    const extraLinks: MapLink[] = [];

    for (const la of corr.linked_apps) {
      const sharedNode =
        baseNodes.find((n) => n.id === `shared:${la.shared}` || n.id === la.shared || n.label === la.shared);
      for (const other of la.apps) {
        const appId = `app:${other}`;
        if (!nodeIds.has(appId)) {
          nodeIds.add(appId);
          extraNodes.push({
            id: appId,
            label: other,
            layer: "app",
            kind: "linked_app",
            status: statusByApp.get(other) ?? "no_data",
          });
        }
        if (sharedNode) {
          const lkKey = `${appId}->${sharedNode.id}`;
          if (!linkKeys.has(lkKey)) {
            linkKeys.add(lkKey);
            extraLinks.push({
              src: appId,
              dst: sharedNode.id,
              kind: "uses",
              source: "static",
            });
          }
        }
      }
    }
    return {
      mergedNodes: [...baseNodes, ...extraNodes],
      mergedLinks: [...baseLinks, ...extraLinks],
    };
  }, [mapApi.data, corr?.linked_apps, sortedApps]);

  return (
    <ViewFrame
      title="Correlation by app"
      loading={(appsApi.loading && !appsApi.data) || (corrApi.loading && !corr)}
      error={appsApi.error ?? corrApi.error}
      actions={<Freshness updatedAt={corr?.generated_at} />}
    >
      <div role="tablist" style={{ display: "flex", gap: 6, flexWrap: "wrap", borderBottom: "1px solid var(--line)", paddingBottom: 8 }}>
        {sortedApps.map((a) => {
          const isActive = a.app === activeApp;
          return (
            <button
              key={a.app}
              type="button"
              role="tab"
              aria-selected={isActive}
              onClick={() => setParam("app", a.app)}
              style={{
                padding: "5px 10px",
                borderRadius: 6,
                border: `1px solid ${isActive ? "var(--brand)" : "var(--line)"}`,
                background: isActive ? "color-mix(in srgb, var(--brand) 14%, transparent)" : "var(--panel)",
                color: isActive ? "var(--brand)" : "var(--text)",
                fontWeight: isActive ? 700 : 500,
                fontSize: 12.5,
                cursor: "pointer",
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
              }}
            >
              <span>{a.name}</span>
              <StatusPill status={a.status} />
            </button>
          );
        })}
      </div>

      {mapApi.data && (
        <MapCanvas
          nodes={mergedNodes}
          links={mergedLinks}
          layers={mapApi.data.layers}
          highlight={highlight}
          selectedId={mergedNodes.find((n) => n.problem?.role === "root")?.id ?? null}
          exportName={`${activeApp}-correlation`}
        />
      )}

      {corr && (
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16, alignItems: "start" }}>
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <h3 style={{ margin: 0, fontSize: 14 }}>Problems ({corr.problems.length})</h3>
            {corr.problems.length === 0 ? (
              (corr.alerts?.length ?? 0) > 0 ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <div style={{ fontSize: 12, fontWeight: 700, color: "var(--warn)" }}>
                    Open alerts ({corr.alerts!.length})
                  </div>
                  {corr.alerts!.map((al) => (
                    <div
                      key={al.id}
                      style={{
                        border: "1px solid var(--line)",
                        borderRadius: 8,
                        padding: 10,
                        background: "var(--panel)",
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                      }}
                    >
                      <div>
                        <div style={{ fontWeight: 700, fontSize: 13 }}>{al.rule_id}</div>
                        <div style={{ fontSize: 12, color: "var(--muted)" }}>
                          {al.component_id}
                          {al.last_value !== null ? ` · value ${al.last_value}` : ""}
                        </div>
                      </div>
                      <span
                        style={{
                          fontSize: 11,
                          fontWeight: 700,
                          textTransform: "uppercase",
                          padding: "2px 8px",
                          borderRadius: 999,
                          border: "1px solid var(--line)",
                        }}
                      >
                        {al.severity}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (corr.causes?.length ?? 0) > 0 ? (
                <div data-testid="app-causes" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  <div style={{ fontSize: 12, fontWeight: 700, color: corr.status === "critical" ? "var(--crit)" : "var(--warn)" }}>
                    No problem record yet. Why {activeApp} is {corr.status}:
                  </div>
                  {corr.causes!.map((c) => (
                    <div
                      key={c.id}
                      style={{
                        border: "1px solid var(--line)",
                        borderLeft: `4px solid ${c.status === "critical" ? "var(--crit)" : "var(--warn)"}`,
                        borderRadius: 8,
                        padding: "8px 10px",
                        background: "var(--panel)",
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        fontSize: 12.5,
                      }}
                    >
                      <span>
                        <strong>{c.label}</strong> <span style={{ color: "var(--muted)" }}>({c.kind})</span>
                      </span>
                      <span style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase" }}>{labelFor("status", c.status)}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <div style={{ color: "var(--muted)", fontSize: 13 }}>
                  No open problems for {activeApp}
                  {corr.status === "critical" ? " (status is critical from live component/host checks)." : "."}
                </div>
              )
            ) : (
              corr.problems.map((p) => (
                <div
                  key={p.id}
                  style={{
                    border: "1px solid var(--line)",
                    borderRadius: 8,
                    padding: 10,
                    background: "var(--panel)",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 700, fontSize: 13 }}>{p.title}</div>
                    <div style={{ fontSize: 12, color: "var(--muted)" }}>
                      {p.alerts} alerts · confidence {Math.round(p.confidence * 100)}%
                    </div>
                  </div>
                  <span style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", padding: "2px 8px", borderRadius: 999, border: "1px solid var(--line)" }}>
                    {labelFor("problem_role", p.role)}
                  </span>
                </div>
              ))
            )}

            <h3 style={{ margin: "8px 0 0", fontSize: 14 }}>Linked apps through shared items</h3>
            {corr.linked_apps.length === 0 ? (
              <div style={{ color: "var(--muted)", fontSize: 13 }}>None</div>
            ) : (
              corr.linked_apps.map((la) => (
                <div key={la.shared} style={{ fontSize: 12.5 }}>
                  <strong>{la.shared}:</strong>{" "}
                  {la.apps.map((other, idx) => (
                    <span key={other}>
                      {idx > 0 ? ", " : ""}
                      <button
                        type="button"
                        onClick={() => setParam("app", other)}
                        style={{ border: "none", background: "transparent", color: "var(--brand)", cursor: "pointer", padding: 0, fontWeight: 600 }}
                      >
                        {other}
                      </button>
                    </span>
                  ))}
                </div>
              ))
            )}
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            <WhatChangedPanel app={activeApp} />
            <h3 style={{ margin: 0, fontSize: 14 }}>Timeline &amp; Root Cause Candidates</h3>
            {corr.candidates.map((c) => (
              <div key={c.id} style={{ border: "1px solid var(--line)", borderRadius: 8, padding: 10, background: "var(--panel)", fontSize: 12.5 }}>
                <strong>#{c.rank} {c.label}</strong> (score {Number.isInteger(c.score) ? c.score : c.score.toFixed(1)})
                <div style={{ color: "var(--muted)", marginTop: 2 }}>{c.reasons.join(" · ")}</div>
              </div>
            ))}
            {corr.timeline.slice(0, 6).map((t, i) => (
              <div key={i} style={{ fontSize: 12, color: "var(--muted)" }}>
                [{t.kind}] {t.text}
              </div>
            ))}
            {primaryProblemId && (
              <VerdictPanel
                problemId={primaryProblemId}
                verdict={null}
                actualRoot={null}
                choices={corr.candidates.map((c) => c.id)}
                onSaved={() => corrApi.reload()}
              />
            )}
          </div>
        </div>
      )}
    </ViewFrame>
  );
}
