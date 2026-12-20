import { DataTable } from "../../shared/DataTable";
import { Tile } from "../../shared/Tile";
import { useApi } from "../../shared/useApi";
import { formatTime } from "../../shared/time";

interface MissedItem {
  incident: string;
  ci: string;
  app: string | null;
  component: string | null;
  opened_at: string;
  short_description: string;
}

/** ServiceNow incidents on monitored CIs that SENTINEL had no problem for. */
export function MissedPanel() {
  const api = useApi<{ days: number; items: MissedItem[]; by_app: Record<string, number> }>("/api/management/missed?days=30");
  return (
    <Tile
      title="Missed by SENTINEL (30d)"
      state={api}
      minHeight={100}
      sources={["servicenow"]}
      empty="Every ServiceNow incident on a monitored CI had a SENTINEL problem within 30 minutes"
      isEmpty={(d) => !(d.items ?? []).length}
    >
      {(d) => (
        <DataTable
          rows={d.items.map((i) => ({ ...i, opened: formatTime(i.opened_at, "short"), where: i.component ?? i.ci }))}
          columns={[
            { key: "incident", label: "Incident" },
            { key: "opened", label: "Opened" },
            { key: "where", label: "Item" },
            { key: "short_description", label: "Description" },
          ]}
        />
      )}
    </Tile>
  );
}
