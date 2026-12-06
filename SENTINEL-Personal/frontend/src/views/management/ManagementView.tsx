import { useMemo, useState } from "react";
import { BarChart } from "../../shared/BarChart";
import { DataTable } from "../../shared/DataTable";
import { Donut } from "../../shared/Donut";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { MissedPanel } from "./MissedPanel";

interface ManagementAppRow extends Record<string, unknown> {
  app: string;
  incidents: number;
  ritms?: number;
  changes: number;
  availability_pct: number | null;
  mttr_minutes: number | null;
}

interface ManagementTicket {
  app: string;
  kind: "INC" | "RITM" | "CHG";
  number: string;
  description: string;
  issue_type: string;
}

interface ManagementResponse {
  days: number;
  apps?: ManagementAppRow[];
  tickets?: ManagementTicket[];
}

export function ManagementView() {
  const { data, error, loading } = useApi<ManagementResponse>("/api/management?days=30");
  const [appFilter, setAppFilter] = useState("");
  const [kindFilter, setKindFilter] = useState<"ALL" | "INC" | "RITM" | "CHG">("ALL");
  const [descFilter, setDescFilter] = useState("");

  const apps = useMemo(() => data?.apps ?? [], [data?.apps]);
  const tickets = useMemo(() => data?.tickets ?? [], [data?.tickets]);

  const filteredApps = useMemo(
    () => (appFilter ? apps.filter((a) => a.app === appFilter) : apps),
    [apps, appFilter]
  );

  const ticketBarData = useMemo(() => {
    const sorted = [...filteredApps]
      .sort((a, b) => (b.incidents + (b.ritms ?? 0) + b.changes) - (a.incidents + (a.ritms ?? 0) + a.changes))
      .slice(0, 12);
    return {
      labels: sorted.map((a) => a.app),
      series: [
        { name: "INC", values: sorted.map((a) => a.incidents ?? 0) },
        { name: "RITM", values: sorted.map((a) => a.ritms ?? 0) },
        { name: "CHANGE", values: sorted.map((a) => a.changes ?? 0) },
      ],
    };
  }, [filteredApps]);

  const issueTypes = useMemo(() => {
    const q = descFilter.trim().toLowerCase();
    const counts = new Map<string, number>();
    for (const t of tickets) {
      if (appFilter && t.app !== appFilter) continue;
      if (kindFilter !== "ALL" && t.kind !== kindFilter) continue;
      if (q && !t.description.toLowerCase().includes(q) && !t.issue_type.toLowerCase().includes(q)) continue;
      counts.set(t.issue_type, (counts.get(t.issue_type) ?? 0) + 1);
    }
    return [...counts.entries()]
      .sort((a, b) => b[1] - a[1])
      .slice(0, 8)
      .map(([label, value]) => ({ label, value }));
  }, [tickets, appFilter, kindFilter, descFilter]);

  return (
    <ViewFrame
      title="Management summary (30d)"
      loading={loading && !data}
      error={error}
      actions={
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <select
            aria-label="Filter by app"
            value={appFilter}
            onChange={(e) => setAppFilter(e.target.value)}
            style={{ padding: "5px 8px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", fontSize: 12 }}
          >
            <option value="">All apps</option>
            {apps.map((a) => (
              <option key={a.app} value={a.app}>{a.app}</option>
            ))}
          </select>
          <select
            aria-label="Filter by ticket type"
            value={kindFilter}
            onChange={(e) => setKindFilter(e.target.value as "ALL" | "INC" | "RITM" | "CHG")}
            style={{ padding: "5px 8px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", fontSize: 12 }}
          >
            <option value="ALL">All types (INC / RITM / CHG)</option>
            <option value="INC">INC only</option>
            <option value="RITM">RITM only</option>
            <option value="CHG">CHANGE only</option>
          </select>
          <input
            type="search"
            aria-label="Filter by ticket description"
            placeholder="Filter description..."
            value={descFilter}
            onChange={(e) => setDescFilter(e.target.value)}
            style={{ padding: "5px 8px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", fontSize: 12 }}
          />
        </div>
      }
    >
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(340px, 1fr))", gap: 14 }}>
        <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 14 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
            <h3 style={{ margin: 0, fontSize: 14 }}>INC / RITM / CHANGE per application</h3>
            <span style={{ fontSize: 11, color: "var(--muted)" }}>
              INC (blue) · RITM (amber) · CHG (red)
            </span>
          </div>
          <BarChart labels={ticketBarData.labels} series={ticketBarData.series} />
        </div>

        <div style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 14 }}>
          <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Common issue types (by ticket description)</h3>
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <Donut slices={issueTypes} />
            <BarChart
              labels={issueTypes.map((i) => i.label)}
              series={[{ name: "Tickets", values: issueTypes.map((i) => i.value) }]}
            />
          </div>
        </div>
      </div>

      <DataTable
        rows={filteredApps}
        loading={loading}
        columns={[
          { key: "app", label: "App" },
          { key: "incidents", label: "INC" },
          { key: "ritms", label: "RITM" },
          { key: "changes", label: "CHANGE" },
          { key: "availability_pct", label: "Availability %" },
          { key: "mttr_minutes", label: "MTTR (min)" },
        ]}
      />
      <div style={{ marginTop: 14 }}>
        <MissedPanel />
      </div>
    </ViewFrame>
  );
}
