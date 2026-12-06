import { Link, useSearchParams } from "react-router-dom";
import { DataTable } from "../../shared/DataTable";
import { KpiStrip } from "../../shared/KpiStrip";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

interface EstateEdge extends Record<string, unknown> {
  source: string;
  sourceName: string;
  target: string;
  targetName: string;
  kind: string;
}

interface EstateMapApp {
  app: string;
  name: string;
  status: string;
  shared: string[];
  components: Array<{ id: string; name: string; kind: string; status: string }>;
}

interface EstateMapPayload {
  apps?: EstateMapApp[];
  shared?: Array<{ id: string; name: string; kind: string }>;
}

interface RiskItem extends Record<string, unknown> {
  kind?: string;
  apps?: string[];
  title?: string;
  detail?: string;
  severity?: string;
}

interface RisksPayload {
  items?: RiskItem[];
}

/** Cross-app dependency edges and single-point risks. */
export function DependenciesView() {
  const [params] = useSearchParams();
  const nodeFilter = params.get("node")?.replace(/^shared\//, "").toLowerCase() ?? "";
  const { data: mapData, error: mapErr, loading: mapLoading } = useApi<EstateMapPayload>("/api/estate/map");
  const { data: risksData } = useApi<RisksPayload>("/api/risks");

  const apps = mapData?.apps ?? [];
  const shared = mapData?.shared ?? [];
  const sharedById = new Map(shared.map((s) => [s.id, s]));

  const allEdges: EstateEdge[] = [];
  for (const app of apps) {
    for (const sid of app.shared ?? []) {
      const sh = sharedById.get(sid);
      allEdges.push({
        source: app.app,
        sourceName: app.name || app.app,
        target: sid,
        targetName: sh?.name ?? sid,
        kind: sh?.kind ?? "shared_infra",
      });
    }
  }
  const edges = nodeFilter
    ? allEdges.filter((e) => e.target.toLowerCase().includes(nodeFilter) || e.source.toLowerCase().includes(nodeFilter))
    : allEdges;

  const nodesCount = apps.length + shared.length;
  const risks = Array.isArray(risksData?.items) ? risksData.items : [];
  const spofs = risks.filter((r) => r.kind === "single_point" || (r.title ?? "").toLowerCase().includes("single"));

  return (
    <ViewFrame title="Dependencies & Blast Radius" loading={mapLoading && !mapData} error={mapErr}>
      <KpiStrip
        items={[
          { label: "Apps & Shared Nodes", value: nodesCount, sublabel: `${apps.length} apps · ${shared.length} shared`, tone: "brand", to: "/impact" },
          { label: "Dependency edges", value: edges.length, sublabel: "App → shared infra links", tone: "ok", to: "/impact" },
          { label: "Single-point risks", value: spofs.length, sublabel: "No redundancy detected", tone: spofs.length > 0 ? "warn" : "ok", to: "/impact" },
          { label: "Total risk items", value: risks.length, sublabel: "Capacity, expiry & change risks", tone: risks.length > 0 ? "warn" : "ok", to: "/changes" },
        ]}
      />

      <DataTable
        rows={edges}
        loading={mapLoading}
        columns={[
          {
            key: "sourceName",
            label: "Application",
            render: (e) => (
              <Link to={`/apps/${encodeURIComponent(e.source)}`} style={{ color: "var(--brand)", fontWeight: 600 }}>
                {e.sourceName}
              </Link>
            ),
          },
          {
            key: "targetName",
            label: "Depends on",
            render: (e) => (
              <Link to="/impact" style={{ color: "var(--text)", fontWeight: 600 }}>
                {e.targetName}
              </Link>
            ),
          },
          { key: "kind", label: "Kind" },
        ]}
      />

      {risks.length > 0 && (
        <div className="kpi-card" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontSize: 13, fontWeight: 700 }}>Dependency &amp; operational risks</span>
            <Link to="/impact" style={{ fontSize: 12, color: "var(--brand)", fontWeight: 600 }}>
              Open Impact map →
            </Link>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 8 }}>
            {risks.slice(0, 8).map((r, i) => (
              <div key={`${r.title ?? "risk"}-${i}`} className="well-inset" style={{ padding: "8px 10px" }}>
                <div style={{ fontSize: 12, fontWeight: 700 }}>{r.title ?? r.kind ?? "Risk"}</div>
                <div style={{ fontSize: 11, color: "var(--muted)" }}>{r.detail ?? (r.apps ?? []).join(", ")}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </ViewFrame>
  );
}
