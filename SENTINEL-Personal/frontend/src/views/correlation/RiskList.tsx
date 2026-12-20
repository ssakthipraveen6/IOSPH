import { Link } from "react-router-dom";
import { nodePath } from "../../shared/EntityLink";

export interface RiskItem {
  kind: "runway" | "expiry" | "change" | "single_point";
  severity: "high" | "medium" | "low";
  item: string;
  title: string;
  detail: string;
  due_at: string | null;
  apps: string[];
  change?: string;
}

export interface RisksResponse {
  generated_at: string;
  items: RiskItem[];
  counts: Record<RiskItem["kind"], number>;
  unavailable: string[];
}

export const RISKS_PATH = "/api/risks";

const KIND_LABEL: Record<RiskItem["kind"], string> = {
  runway: "Capacity",
  expiry: "Expiry",
  change: "Planned change",
  single_point: "Single point",
};

const SEVERITY_COLOR: Record<RiskItem["severity"], string> = {
  high: "var(--crit)",
  medium: "var(--warn)",
  low: "var(--muted)",
};

/** What may break next: one row per risk, worst first, with the apps behind it. */
export function RiskList({ items, limit }: { items: RiskItem[]; limit?: number }) {
  const shown = limit ? items.slice(0, limit) : items;
  return (
    <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 8 }}>
      {shown.map((r) => (
        <li
          key={`${r.kind}|${r.item}|${r.title}`}
          style={{ display: "flex", gap: 10, alignItems: "baseline", fontSize: 13, borderLeft: `3px solid ${SEVERITY_COLOR[r.severity]}`, paddingLeft: 8 }}
        >
          <span style={{ minWidth: 96, color: "var(--muted)", fontSize: 12 }}>{KIND_LABEL[r.kind]}</span>
          <span style={{ flex: 1, minWidth: 0 }}>
            <strong>
              {(() => {
                const to =
                  r.kind === "expiry"
                    ? "/licences"
                    : r.kind === "change"
                      ? `/changes?q=${encodeURIComponent(r.change ?? r.title)}`
                      : nodePath(r.item);
                return to ? (
                  <Link to={to} style={{ color: "var(--brand)" }}>
                    {r.title}
                  </Link>
                ) : (
                  r.title
                );
              })()}
            </strong>
            {r.detail && <span style={{ color: "var(--muted)" }}> · {r.detail}</span>}
            {r.apps.length > 0 && (
              <span style={{ display: "block", fontSize: 12, color: "var(--muted)" }}>
                Apps:{" "}
                {r.apps.map((a, i) => (
                  <span key={a}>
                    {i > 0 && ", "}
                    <Link to={`/apps/${a}`}>{a}</Link>
                  </span>
                ))}
              </span>
            )}
          </span>
        </li>
      ))}
      {limit && items.length > limit && (
        <li style={{ fontSize: 12 }}>
          <Link to="/problems?view=map&tab=risks">{items.length - limit} more</Link>
        </li>
      )}
    </ul>
  );
}
