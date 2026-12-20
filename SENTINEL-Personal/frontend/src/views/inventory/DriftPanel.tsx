import { useApi } from "../../shared/useApi";
import { formatTime } from "../../shared/time";
import { Skeleton } from "../../shared/Skeleton";

export interface DriftFinding {
  kind: string;
  severity: "warning" | "info";
  item: string;
  apps: string[];
  detail: string;
  fix: string;
}

interface DriftResponse {
  generated_at: string;
  findings: DriftFinding[];
  counts: Record<string, number>;
  warnings: number;
  discovery: { avi_links: number; avi_last_seen: string | null; stale_links: number };
}

const KIND_LABEL: Record<string, string> = {
  avi_member_not_in_inventory: "Avi pool member in no hosts file",
  avi_member_other_app: "Avi pool member listed under another app",
  avi_vs_no_members: "No pool members found for VIP",
  agent_unknown_host: "Host sends data but is in no app",
  agent_never_reported: "Listed host never reported",
  agent_silent: "Listed host went silent",
  stale_link: "Discovered link no longer seen",
  auto_shared: "Used by several apps (treated as shared)",
  undeclared_dependency: "App talks to another app it does not declare",
  unknown_peer: "Servers talk to an address in no hosts file",
};

const cell = { padding: "6px 8px", borderBottom: "1px solid var(--line)", verticalAlign: "top" } as const;

/** Where Avi discovery and agents disagree with the YAML and hosts files, so the team can fix the inventory. */
export function DriftPanel() {
  const { data, error, loading } = useApi<DriftResponse>("/api/inventory/drift");
  const findings = data?.findings ?? [];
  return (
    <section aria-label="Inventory drift" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <h2 style={{ fontSize: 16, margin: "8px 0 0" }}>Inventory drift</h2>
      <div style={{ fontSize: 13, color: "var(--muted)" }}>
        Correlation is only as good as the inventory. These are the places where what SENTINEL sees differs from the YAML and hosts files.
        {data && (
          <>
            {" "}Avi links found: {data.discovery.avi_links}
            {data.discovery.avi_last_seen ? ` (last ${formatTime(data.discovery.avi_last_seen, "short")})` : " (Avi discovery has not run yet)"}.
          </>
        )}
      </div>
      {loading && !data && <div aria-busy="true" aria-label="Loading"><Skeleton width="100%" height={60} radius={8} /></div>}
      {error && <div role="alert" style={{ fontSize: 13, color: "var(--crit)" }}>{error}</div>}
      {data && findings.length === 0 && <div role="status" style={{ fontSize: 13, color: "var(--ok)" }}>No drift found.</div>}
      {findings.length > 0 && (
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead>
              <tr style={{ textAlign: "left" }}>
                <th style={cell}>Finding</th>
                <th style={cell}>Item</th>
                <th style={cell}>Apps</th>
                <th style={cell}>Detail</th>
                <th style={cell}>What to do</th>
              </tr>
            </thead>
            <tbody>
              {findings.map((f, i) => (
                <tr key={`${f.kind}-${f.item}-${i}`}>
                  <td style={{ ...cell, color: f.severity === "warning" ? "var(--warn)" : "var(--text)" }}>{KIND_LABEL[f.kind] ?? f.kind}</td>
                  <td style={{ ...cell, fontFamily: "monospace" }}>{f.item}</td>
                  <td style={cell}>{f.apps.join(", ") || "-"}</td>
                  <td style={cell}>{f.detail}</td>
                  <td style={cell}>{f.fix}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
