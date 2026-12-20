import { useMemo, useState } from "react";
import { StatTile } from "../../shared/StatTile";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import type { SharedInfraResponse, SharedItemRow } from "./types";

const PERIODS = [
  { days: 30, label: "30 days" },
  { days: 90, label: "90 days" },
  { days: 365, label: "12 months" },
];

const FOUND_BY: Record<string, string> = {
  sentinel: "SENTINEL",
  owner_inc: "Owner INC on CI",
  linked: "Linked INC",
};

const SOURCE_NOTE: Record<string, string> = {
  not_configured: "ServiceNow is not set up, so only SENTINEL's own problems are counted.",
  unavailable: "ServiceNow did not answer, so only SENTINEL's own problems are counted right now.",
};

const cell = { padding: "7px 10px", borderBottom: "1px solid var(--line)", verticalAlign: "top" as const, textAlign: "left" as const };
const head = { ...cell, color: "var(--muted)", fontWeight: 600, fontSize: 12 };
const panel = { background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 14 };

function asStatus(s: string): HealthStatus {
  return (["healthy", "warning", "critical", "no_data", "maintenance", "disabled"].includes(s) ? s : "no_data") as HealthStatus;
}

function fmtDate(iso: string): string {
  return iso.slice(0, 10);
}

function fmtMinutes(m: number): string {
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  return `${h} h ${m % 60} min`;
}

/** "Shared infra: not ours, affects us": shared items other teams own and the incidents they caused us. */
export function SharedInfraPanel() {
  const [days, setDays] = useState(90);
  const [selected, setSelected] = useState<string | null>(null);
  const { data, error, loading, degraded } = useApi<SharedInfraResponse>(`/api/shared-infra?days=${days}`);

  const items = useMemo(() => data?.items ?? [], [data?.items]);
  const log = useMemo(
    () => (data?.incidents ?? []).filter((i) => !selected || i.shared_id === selected),
    [data?.incidents, selected]
  );
  const top = items.find((i) => i.incidents > 0);
  const selectedName = items.find((i) => i.id === selected)?.name;
  const snowNote = data ? SOURCE_NOTE[data.sources.servicenow] : undefined;

  function pick(row: SharedItemRow) {
    if (row.incidents === 0) return;
    setSelected((cur) => (cur === row.id ? null : row.id));
  }

  return (
    <ViewFrame
      title="Shared infra: not ours, affects us"
      loading={loading && !data}
      error={error}
      degraded={degraded}
      actions={
        <div role="group" aria-label="Period" style={{ display: "flex", gap: 6 }}>
          {PERIODS.map((p) => (
            <button
              key={p.days}
              type="button"
              aria-pressed={days === p.days}
              onClick={() => {
                setDays(p.days);
                setSelected(null);
              }}
              style={{
                padding: "5px 10px",
                borderRadius: 6,
                fontSize: 12,
                cursor: "pointer",
                border: `1px solid ${days === p.days ? "var(--brand)" : "var(--line)"}`,
                background: days === p.days ? "var(--brand)" : "var(--panel)",
                color: days === p.days ? "#fff" : "var(--text)",
              }}
            >
              {p.label}
            </button>
          ))}
        </div>
      }
    >
      <p style={{ margin: "0 0 12px", fontSize: 13, color: "var(--muted)" }}>
        Infra other teams own that our tools depend on. Every shared item in shared.yaml is watched by default from our side.
        An incident counts when a shared item caused an issue to one of our tools: SENTINEL found it as the root cause, an owner-team
        ServiceNow incident on the item's CI overlapped an issue on our tools (within {data?.match_window_minutes ?? 60} min), or our
        incident is linked to theirs. Each incident is counted once.
      </p>
      {snowNote && (
        <div role="note" style={{ ...panel, padding: "8px 12px", marginBottom: 12, fontSize: 13, borderLeft: "3px solid var(--warn)" }}>
          {snowNote}
        </div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 12, marginBottom: 14 }}>
        <StatTile label="Shared items hurting our tools now" value={data?.totals.hurting_now} loading={loading && !data}
          tone={data && data.totals.hurting_now > 0 ? "crit" : "ok"} />
        <StatTile label="Incidents caused by shared infra" value={data?.totals.incidents} loading={loading && !data}
          hint={data ? `${data.totals.p1} P1, ${data.totals.p2} P2` : undefined}
          tone={data && data.totals.p1 > 0 ? "crit" : data && data.totals.incidents > 0 ? "warn" : undefined} />
        <StatTile label="Minutes our tools lost to them" value={data ? data.totals.minutes : null} loading={loading && !data}
          hint={data ? `${data.totals.apps_hit.length} of our apps hit` : undefined}
          tone={data && data.totals.minutes > 0 ? "warn" : undefined} />
        <StatTile label="Top cause" value={top ? `${top.name} (${top.incidents})` : "None"} loading={loading && !data} />
        <StatTile label="Shared items watched" value={data ? `${data.totals.watched} of ${data.totals.items}` : null}
          loading={loading && !data} tone={data && data.totals.watched < data.totals.items ? "warn" : "ok"}
          hint="Not watched = no check and no app component has data for it" />
      </div>

      <div style={{ ...panel, marginBottom: 14, overflowX: "auto" }}>
        <h3 style={{ margin: "0 0 6px", fontSize: 14 }}>Not ours, but affects us</h3>
        <p style={{ margin: "0 0 8px", fontSize: 12, color: "var(--muted)" }}>
          Click a row with incidents to see them below. L0 = checks from our side, no access needed. L1 = read-only API or user from the owner team.
        </p>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
          <thead>
            <tr>
              <th style={head}>Shared item</th>
              <th style={head}>Owner team</th>
              <th style={head}>Access</th>
              <th style={head}>How SENTINEL watches it</th>
              <th style={head}>Status now</th>
              <th style={head}>Incidents</th>
              <th style={head}>Minutes lost</th>
              <th style={head}>Our tools hit</th>
            </tr>
          </thead>
          <tbody>
            {items.map((r) => (
              <tr
                key={r.id}
                data-testid={`shared-row-${r.id}`}
                tabIndex={r.incidents > 0 ? 0 : -1}
                data-selected={selected === r.id ? "true" : undefined}
                onClick={() => pick(r)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    pick(r);
                  }
                }}
                style={{
                  cursor: r.incidents > 0 ? "pointer" : "default",
                  background: selected === r.id ? "color-mix(in srgb, var(--brand) 10%, transparent)" : undefined,
                  borderLeft: "3px dashed var(--warn)",
                }}
              >
                <td style={cell}>
                  <b>{r.name}</b>
                  <div style={{ fontSize: 11, color: "var(--muted)" }}>{r.snow_ci}</div>
                </td>
                <td style={cell}>{r.owner_group}</td>
                <td style={cell}>
                  <span style={{ border: "1px solid var(--line)", borderRadius: 4, padding: "0 6px", fontSize: 12, fontWeight: 600 }}>{r.level}</span>
                </td>
                <td style={cell}>
                  {r.how}
                  {!r.watched && r.enabled && (
                    <div style={{ fontSize: 11, color: "var(--warn)" }}>Not watched yet: {r.status_reason}</div>
                  )}
                  {!r.enabled && <div style={{ fontSize: 11, color: "var(--muted)" }}>Switched off: {r.off_reason || "no reason given"}</div>}
                </td>
                <td style={cell} title={r.status_reason}>
                  <StatusPill status={asStatus(r.status)} />
                </td>
                <td style={cell}>
                  <b>{r.incidents}</b>
                  {r.p1 > 0 && <span style={{ marginLeft: 6, fontSize: 11, color: "var(--crit)" }}>{r.p1} P1</span>}
                </td>
                <td style={cell}>{r.minutes > 0 ? fmtMinutes(r.minutes) : "-"}</td>
                <td style={cell}>{r.tools.length ? r.tools.join(", ") : "-"}</td>
              </tr>
            ))}
            {data && items.length === 0 && (
              <tr>
                <td style={cell} colSpan={8}>No shared items in shared.yaml for this environment.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div style={{ ...panel, overflowX: "auto" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <h3 style={{ margin: 0, fontSize: 14 }}>
            Incident log: caused by shared infra
            <span style={{ fontWeight: 400, fontSize: 12, color: "var(--muted)" }}>
              {" "}
              ({selectedName ?? "all items"}, last {PERIODS.find((p) => p.days === days)?.label}, {log.length} incidents)
            </span>
          </h3>
          {selected && (
            <button type="button" onClick={() => setSelected(null)} style={{ fontSize: 12, padding: "4px 10px" }}>
              Show all items
            </button>
          )}
        </div>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13, marginTop: 8 }}>
          <thead>
            <tr>
              <th style={head}>Started</th>
              <th style={head}>Our INC</th>
              <th style={head}>Owner team INC</th>
              <th style={head}>Shared item</th>
              <th style={head}>Priority</th>
              <th style={head}>Duration</th>
              <th style={head}>Our tools hit</th>
              <th style={head}>What happened</th>
              <th style={head}>Found by</th>
              <th style={head}>Status</th>
            </tr>
          </thead>
          <tbody>
            {log.map((i) => (
              <tr key={`${i.shared_id}-${i.owner_inc ?? i.problem_id ?? i.started_at}`}>
                <td style={{ ...cell, whiteSpace: "nowrap" }}>{fmtDate(i.started_at)}</td>
                <td style={{ ...cell, whiteSpace: "nowrap" }}>{i.our_inc ?? "-"}</td>
                <td style={{ ...cell, whiteSpace: "nowrap" }}>{i.owner_inc ?? "-"}</td>
                <td style={cell}>{i.shared_name}</td>
                <td style={cell}>{i.priority ?? "-"}</td>
                <td style={{ ...cell, whiteSpace: "nowrap" }}>{fmtMinutes(i.minutes)}</td>
                <td style={cell}>{i.tools.join(", ")}</td>
                <td style={cell}>{i.what}</td>
                <td style={cell}>{i.found_by.map((f) => FOUND_BY[f] ?? f).join(" + ")}</td>
                <td style={cell}>
                  <StatusPill status={i.status === "open" ? "critical" : "healthy"} label={i.status === "open" ? "Open" : "Resolved"} />
                </td>
              </tr>
            ))}
            {data && log.length === 0 && (
              <tr>
                <td style={cell} colSpan={10}>No incidents caused by shared infra in this period.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </ViewFrame>
  );
}
