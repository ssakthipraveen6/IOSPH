import { EntityLink } from "../../shared/EntityLink";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { Tile } from "../../shared/Tile";
import { useApi } from "../../shared/useApi";

interface TopologyComponent {
  id: string;
  name: string;
  kind: string;
  status: HealthStatus;
}

interface TopologyApp {
  app: string;
  name: string;
  status: HealthStatus;
  layers: {
    edge: TopologyComponent[];
    hosts: TopologyComponent[];
    data: TopologyComponent[];
  };
}

export function Topology() {
  const topo = useApi<{ apps?: TopologyApp[] }>("/api/topology");

  return (
    <Tile
      title="Topology"
      state={topo}
      minHeight={140}
      empty="No topology data"
      isEmpty={(d) => (d.apps ?? []).length === 0}
    >
      {(d) => (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))", gap: 14 }}>
          {(d.apps ?? []).map((app) => (
            <div
              key={app.app}
              style={{
                background: "var(--panel)",
                border: "1px solid var(--line)",
                borderRadius: 8,
                padding: 14,
                display: "flex",
                flexDirection: "column",
                gap: 10,
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <EntityLink kind="app" id={app.app} label={app.name} />
                <StatusPill status={app.status} />
              </div>
              {(["edge", "hosts", "data"] as const).map((layer) => (
                <div key={layer} style={{ borderTop: "1px solid var(--line)", paddingTop: 6 }}>
                  <div style={{ fontSize: 11, textTransform: "uppercase", color: "var(--muted)", marginBottom: 4 }}>
                    {layer}
                  </div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                    {app.layers[layer].map((c) => (
                      <span
                        key={c.id}
                        style={{
                          fontSize: 12,
                          padding: "2px 6px",
                          borderRadius: 4,
                          border: "1px solid var(--line)",
                        }}
                      >
                        {c.name}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ))}
        </div>
      )}
    </Tile>
  );
}
