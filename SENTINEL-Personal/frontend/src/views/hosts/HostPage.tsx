import { useState } from "react";
import { useParams } from "react-router-dom";
import { CapacityBar } from "../../shared/CapacityBar";
import { FixRequestButton } from "../../shared/FixRequestButton";
import { ScopedChanges } from "../../shared/ScopedChanges";
import { ScopedLogs } from "../../shared/ScopedLogs";
import { Tile } from "../../shared/Tile";
import { useApi } from "../../shared/useApi";

interface DiskRow {
  mount: string;
  size: number;
  used_pct: number;
  days_until_full: number | null;
}

interface HostDetail {
  host: string;
  os: string | null;
  cpu_per_core: Array<{ cpu?: string; core?: string | number; pct: number }>;
  disks: DiskRow[];
  top_processes: Array<{ name: string; cpu: number; mem: number }>;
  services_down: string[];
  fix_actions: Array<{ id: string; title: string; disabled: boolean; component_id?: string }>;
}

export function HostPage() {
  const { host } = useParams<{ host: string }>();
  const hostApi = useApi<HostDetail>(host ? `/api/hosts/${encodeURIComponent(host)}` : null);
  const [tab, setTab] = useState<"overview" | "resources" | "jvm" | "processes" | "logs" | "changes">("resources");

  const data = hostApi.data;
  const sortedDisks = [...(data?.disks ?? [])].sort((a, b) => b.used_pct - a.used_pct);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <h2 style={{ margin: 0, fontSize: 20 }}>{data?.host ?? host ?? ""}</h2>

      {hostApi.error && !data && (
        <div role="alert" style={{ color: "var(--crit)", fontSize: 13 }}>{hostApi.error}</div>
      )}

      <div style={{ display: "flex", gap: 8, borderBottom: "1px solid var(--line)", paddingBottom: 8 }}>
        {(["overview", "resources", "jvm", "processes", "logs", "changes"] as const).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setTab(t)}
            style={{
              padding: "6px 12px",
              borderRadius: 4,
              border: "1px solid var(--line)",
              background: tab === t ? "var(--brand)" : "var(--panel)",
              color: tab === t ? "#ffffff" : "var(--text)",
              cursor: "pointer",
              textTransform: "capitalize",
            }}
          >
            {t}
          </button>
        ))}
      </div>

      {tab === "resources" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <Tile title="CPU per core" state={hostApi} minHeight={48} empty="No CPU samples">
            {(d) => (
              <div data-testid="cpu-strip" style={{ display: "flex", flexWrap: "wrap", gap: 2 }}>
                {d.cpu_per_core.map((c, i) => (
                  <div
                    key={String(c.cpu ?? c.core ?? i)}
                    title={`Core ${c.cpu ?? c.core ?? i}: ${c.pct}%`}
                    style={{
                      width: 10,
                      height: 18,
                      borderRadius: 2,
                      background: c.pct > 85 ? "var(--crit)" : c.pct > 60 ? "var(--warn)" : "var(--ok)",
                    }}
                  />
                ))}
              </div>
            )}
          </Tile>

          <Tile title="Disks" state={hostApi} minHeight={80} empty="No disks">
            {() => (
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {sortedDisks.map((d) => (
                  <div
                    key={d.mount}
                    data-testid="disk-row"
                    style={{ display: "flex", alignItems: "center", gap: 12, fontSize: 13 }}
                  >
                    <span style={{ minWidth: 120 }}>{d.mount}</span>
                    <CapacityBar pct={d.used_pct} />
                  </div>
                ))}
              </div>
            )}
          </Tile>
        </div>
      )}

      {tab === "overview" && (
        <Tile title="Host overview" state={hostApi} minHeight={80}>
          {(d) => (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div style={{ color: "var(--muted)", fontSize: 13 }}>OS: {d.os ?? "Unknown"}</div>
              {d.fix_actions.length > 0 && (
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                  <span style={{ fontSize: 13, fontWeight: 600 }}>Fix actions:</span>
                  {d.fix_actions.map((fa) =>
                    fa.component_id ? (
                      <FixRequestButton
                        key={`${fa.component_id}-${fa.id}`}
                        componentId={fa.component_id}
                        actionId={fa.id}
                        label={`Request ${fa.title}`}
                        disabled={fa.disabled}
                      />
                    ) : null
                  )}
                </div>
              )}
            </div>
          )}
        </Tile>
      )}
      {tab === "jvm" && <div style={{ color: "var(--muted)", fontSize: 13 }}>No JVM data.</div>}
      {tab === "processes" && <div style={{ color: "var(--muted)", fontSize: 13 }}>No process data.</div>}
      {tab === "logs" && <ScopedLogs host={host} />}
      {tab === "changes" && <ScopedChanges host={host} />}
    </div>
  );
}
