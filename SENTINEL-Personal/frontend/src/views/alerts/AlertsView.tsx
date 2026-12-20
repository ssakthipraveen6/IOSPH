import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { apiFetch } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { EntityLink } from "../../shared/EntityLink";
import { KpiStrip } from "../../shared/KpiStrip";
import { StatusPill } from "../../shared/StatusPill";
import { readApiError, useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { formatTime } from "../../shared/time";

interface AlertInboxItem extends Record<string, unknown> {
  id: string;
  component_id: string;
  rule_id?: string;
  severity: string;
  started_at?: string;
  acknowledged_by?: string | null;
  escalated_at?: string | null;
  noise?: boolean;
}

interface OncallNow {
  region: string;
  escalation_after_min: number;
  fallback_email: string | null;
  shift: { date: string; primary: string; secondary: string; manager: string } | null;
  rota_sync?: {
    every_min: number;
    last: { at: string; ok: boolean; saved: number; error: string | null } | null;
  } | null;
}

function RotaSyncLine({ sync }: { sync: NonNullable<OncallNow["rota_sync"]> }) {
  const last = sync.last;
  const when = last ? formatTime(last.at, "short") : null;
  return (
    <div data-testid="rota-sync" style={{ fontSize: 13, marginBottom: 12, color: last && !last.ok ? "var(--crit)" : "var(--muted)" }}>
      The rota is read from the wiki every {sync.every_min} minutes.{" "}
      {!last && "It has not been read yet."}
      {last?.ok && `Last read ${when}: ${last.saved} shifts.`}
      {last && !last.ok && `Last read failed ${when}: ${last.error}. The rota from the read before stays in use.`}
    </div>
  );
}

interface DynatraceProblem extends Record<string, unknown> {
  id: string;
  display_id: string;
  title: string;
  severity: string;
  impact: string;
  started_at: string | null;
  apps: string[];
  zones: string[];
  entities: string[];
  url: string;
}

interface DynatraceFeed {
  configured: boolean;
  sync: { at: string; ok: boolean; error: string | null; count: number } | null;
  items: DynatraceProblem[];
}

/** Open problems from the optional Dynatrace feed; hidden when the feed is not set up. */
function DynatraceProblems({ feed }: { feed: DynatraceFeed }) {
  const items = feed.items ?? [];
  if (!feed.configured && items.length === 0) return null;
  const sync = feed.sync;
  return (
    <section data-testid="dynatrace-problems" style={{ marginTop: 20 }}>
      <h3 style={{ fontSize: 14, margin: "0 0 6px" }}>From Dynatrace ({items.length} open)</h3>
      {sync && !sync.ok && (
        <div style={{ fontSize: 13, color: "var(--crit)", marginBottom: 8 }}>
          {sync.error} The list below is from the last good read.
        </div>
      )}
      {items.length === 0 ? (
        <EmptyState message="No open Dynatrace problems." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={items}
            defaultSort={{ key: "started_at", dir: "desc" }}
            columns={[
              {
                key: "title",
                label: "Problem",
                render: (p) =>
                  p.url ? (
                    <a href={p.url} target="_blank" rel="noreferrer">
                      {p.display_id ? `${p.display_id}: ` : ""}
                      {p.title}
                    </a>
                  ) : (
                    p.title
                  ),
              },
              { key: "severity", label: "Type", render: (p) => p.severity.replace(/_/g, " ").toLowerCase() },
              {
                key: "apps",
                label: "Apps",
                render: (p) => (p.apps.length ? p.apps.join(", ") : p.zones.join(", ") || "—"),
              },
              { key: "entities", label: "Affected", render: (p) => p.entities.slice(0, 3).join(", ") || "—" },
              {
                key: "started_at",
                label: "Started",
                render: (p) => (p.started_at ? formatTime(p.started_at, "short") : "—"),
              },
            ]}
          />
        </div>
      )}
    </section>
  );
}

const ROLE_RANK: Record<string, number> = { viewer: 0, operator: 1, manager: 2, admin: 3 };

const buttonStyle = {
  padding: "6px 12px",
  borderRadius: 4,
  border: "1px solid var(--line)",
  background: "var(--panel)",
  color: "var(--text)",
  textDecoration: "none",
  fontSize: 13,
  cursor: "pointer",
} as const;

/** Alerts inbox with acknowledge, the on-call person now, and the on-call rota template and upload. */
export function AlertsView() {
  const inbox = useApi<{ items?: AlertInboxItem[] }>("/api/inbox");
  const oncall = useApi<OncallNow>("/api/oncall/current");
  const me = useApi<{ user?: { username: string; role: string } }>("/api/auth/me");
  const dynatrace = useApi<DynatraceFeed>("/api/dynatrace/problems");
  const rank = ROLE_RANK[me.data?.user?.role ?? "viewer"] ?? 0;
  const [message, setMessage] = useState<string | null>(null);
  const [params] = useSearchParams();
  const focusId = params.get("id");
  const allItems = inbox.data?.items ?? [];
  const focused = focusId ? allItems.filter((i) => i.id === focusId) : [];
  // A link from Correlation or a chat card opens one alert; if it has cleared, show everything.
  const items = focused.length > 0 ? focused : allItems;

  async function acknowledge(id: string, noise = false) {
    const qs = noise ? "?noise=true" : "";
    const r = await apiFetch(`/api/inbox/${encodeURIComponent(id)}/ack${qs}`, { method: "POST" });
    setMessage(r.ok ? null : await readApiError(r));
    inbox.reload();
  }

  async function uploadRota(file: File) {
    const fmt = file.name.toLowerCase().endsWith(".csv") ? "csv" : "xlsx";
    const r = await apiFetch(`/api/oncall/rota?fmt=${fmt}`, { method: "POST", body: await file.arrayBuffer() });
    setMessage(r.ok ? `Rota uploaded: ${(await r.json()).saved} shifts saved.` : await readApiError(r));
    oncall.reload();
  }

  const shift = oncall.data?.shift;

  return (
    <ViewFrame
      title="Alerts & On-Call"
      loading={inbox.loading && !inbox.data}
      error={inbox.error}
      actions={
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <a href="/api/oncall/template" download="oncall-template.xlsx" style={buttonStyle}>
            Download on-call template
          </a>
          {rank >= ROLE_RANK.manager && (
            <label style={buttonStyle}>
              Upload rota
              <input
                type="file"
                accept=".xlsx,.csv"
                aria-label="Upload on-call rota"
                style={{ display: "none" }}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void uploadRota(f);
                  e.target.value = "";
                }}
              />
            </label>
          )}
        </div>
      }
    >
      {items.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          <KpiStrip
            items={[
              { label: "Open Inbox Alerts", value: items.length, sublabel: "Active alert items", tone: "brand" },
              {
                label: "Critical",
                value: items.filter((i) => String(i.severity).toLowerCase() === "critical").length,
                sublabel: "Immediate paging",
                tone: items.some((i) => String(i.severity).toLowerCase() === "critical") ? "crit" : "ok",
              },
              {
                label: "Acknowledged",
                value: items.filter((i) => Boolean(i.acknowledged_by)).length,
                sublabel: "Claimed by operator",
                tone: "ok",
              },
            ]}
          />
        </div>
      )}
      <div data-testid="oncall-now" style={{ fontSize: 13, marginBottom: 12, color: "var(--muted)" }}>
        {shift ? (
          <>
            On call today ({oncall.data?.region}): <strong style={{ color: "var(--text)" }}>{shift.primary}</strong>, secondary{" "}
            <strong style={{ color: "var(--text)" }}>{shift.secondary}</strong>, manager {shift.manager}.
          </>
        ) : (
          <>No on-call rota covers today{oncall.data?.region ? ` (${oncall.data.region})` : ""}.</>
        )}{" "}
        {oncall.data &&
          (shift || oncall.data.fallback_email
            ? `Critical alerts nobody acknowledges within ${oncall.data.escalation_after_min} minutes are e-mailed to ${shift?.secondary ?? oncall.data.fallback_email}.`
            : "Escalation is off until a rota is uploaded or an escalation e-mail is set.")}
      </div>
      {oncall.data?.rota_sync && <RotaSyncLine sync={oncall.data.rota_sync} />}
      {message && (
        <div role="status" style={{ fontSize: 13, marginBottom: 12 }}>
          {message}
        </div>
      )}
      {focusId && !inbox.loading && (
        <div role="status" data-testid="alert-focus" style={{ fontSize: 13, marginBottom: 12 }}>
          {focused.length > 0 ? `Showing alert ${focusId}. ` : `Alert ${focusId} is no longer in the inbox (it has cleared). Showing all firing alerts. `}
          <Link to="/alerts">Show all alerts</Link>
        </div>
      )}
      {items.length === 0 && !inbox.loading ? (
        <EmptyState message="Inbox is clear." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={items}
            defaultSort={{ key: "started_at", dir: "desc" }}
            columns={[
              {
                key: "component_id",
                label: "Component",
                render: (i) => <EntityLink kind="component" id={i.component_id} />,
              },
              { key: "rule_id", label: "Rule", render: (i) => i.rule_id ?? "—" },
              {
                key: "severity",
                label: "Severity",
                render: (i) => <StatusPill status={i.severity === "critical" ? "critical" : "warning"} />,
              },
              { key: "started_at", label: "Started", render: (i) => i.started_at ?? "—" },
              {
                key: "acknowledged_by",
                label: "Owner",
                render: (i) =>
                  i.acknowledged_by ? (
                    <span>
                      Acknowledged by {i.acknowledged_by}
                      {i.noise ? " (noise)" : ""}
                    </span>
                  ) : rank >= ROLE_RANK.operator ? (
                    <span style={{ display: "inline-flex", gap: 6, flexWrap: "wrap" }}>
                      <button type="button" style={buttonStyle} onClick={() => void acknowledge(i.id, false)}>
                        Acknowledge
                      </button>
                      <button type="button" style={buttonStyle} onClick={() => void acknowledge(i.id, true)}>
                        Ack as noise
                      </button>
                    </span>
                  ) : (
                    "Not acknowledged"
                  ),
              },
              {
                key: "escalated_at",
                label: "Escalated",
                render: (i) => (i.escalated_at ? `Yes, ${i.escalated_at}` : "—"),
              },
            ]}
          />
        </div>
      )}
      {dynatrace.data && <DynatraceProblems feed={dynatrace.data} />}
    </ViewFrame>
  );
}
