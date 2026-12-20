import type { ReactNode } from "react";
import { StatTile, type TileTone } from "../../shared/StatTile";
import { StatusPill } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import type { LeadershipResponse } from "./types";

const panel = { background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 14 };
const cell = { padding: "6px 8px", borderBottom: "1px solid var(--line)", textAlign: "left" as const, verticalAlign: "top" as const };
const head = { ...cell, color: "var(--muted)", fontWeight: 600, fontSize: 12 };

function Panel({ title, children, note }: { title: string; children: ReactNode; note?: ReactNode }) {
  return (
    <section style={{ ...panel, overflowX: "auto" }} aria-label={title}>
      <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>{title}</h3>
      {children}
      {note && <p style={{ margin: "8px 0 0", fontSize: 12, color: "var(--muted)" }}>{note}</p>}
    </section>
  );
}

function NoData({ reason }: { reason: string | null | undefined }) {
  return <p style={{ margin: 0, fontSize: 13, color: "var(--muted)" }}>No data yet: {reason ?? "source not available"}</p>;
}

function mins(v: number | null | undefined): string {
  if (v === null || v === undefined) return "-";
  return v < 60 ? `${Math.round(v)} min` : `${Math.floor(v / 60)} h ${Math.round(v % 60)} min`;
}

function trend(cur: number | null, prev: number | null): string | undefined {
  if (cur === null || prev === null) return undefined;
  if (cur === prev) return "same as the period before";
  return cur > prev ? `up ${cur - prev} on the period before` : `down ${prev - cur} on the period before`;
}

/** One page for the DevOps leadership: availability, P1/P2, causes, changes, DR, security, risks. */
export function LeadershipSummary() {
  const { data, error, loading, degraded } = useApi<LeadershipResponse>("/api/leadership?days=30");
  const busy = loading && !data;
  const a = data?.availability;
  const inc = data?.incidents;
  const shared = data?.shared_infra;
  const sec = data?.security;
  const chg = data?.changes;
  const dr = data?.dr;

  const tone = (bad: boolean, warn = false): TileTone => (bad ? "crit" : warn ? "warn" : "ok");

  return (
    <ViewFrame title="Leadership: our DevOps tools (last 30 days)" loading={busy} error={error} degraded={degraded}>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 12, marginBottom: 14 }}>
        <StatTile label="Apps meeting their SLO" loading={busy}
          value={a && a.state === "ok" ? `${a.met} of ${a.total}` : "No data"}
          hint={a && a.below.length ? `Below: ${a.below.join(", ")}` : a?.reason ?? undefined}
          tone={a && a.state === "ok" ? tone(a.met < a.total) : undefined} to="/management?tab=slos" />
        <StatTile label="P1 / P2 on our tools" loading={busy}
          value={inc && inc.p1 !== null ? `${inc.p1} / ${inc.p2}` : "No data"}
          hint={inc && inc.p1 !== null ? trend((inc.p1 ?? 0) + (inc.p2 ?? 0), (inc.prev_p1 ?? 0) + (inc.prev_p2 ?? 0)) : inc?.reason ?? undefined}
          tone={inc && inc.p1 !== null ? tone((inc.p1 ?? 0) > 0, (inc.p2 ?? 0) > 0) : undefined} />
        <StatTile label="Minutes lost to shared infra" loading={busy} value={shared ? shared.minutes : null}
          hint={data?.causes.shared_pct !== null && data?.causes.shared_pct !== undefined ? `${data.causes.shared_pct}% of all problem time` : undefined}
          tone={shared ? tone(false, shared.minutes > 0) : undefined} to="/leadership?tab=shared" />
        <StatTile label="Tools with a passed DR / restore test" loading={busy}
          value={dr && dr.state === "ok" ? `${dr.ok} of ${dr.total}` : "Not recorded"}
          hint={dr && dr.state !== "ok" ? dr.reason ?? undefined : undefined}
          tone={dr && dr.state === "ok" ? tone(dr.ok < dr.total / 2, dr.ok < dr.total) : "warn"} />
        <StatTile label="Critical CVEs past patch SLA" loading={busy}
          value={sec ? sec.critical_past_sla : null}
          hint={sec ? `${sec.critical_open} critical, ${sec.high_open} high open (SLA ${sec.sla_days.critical} / ${sec.sla_days.high} days)` : undefined}
          tone={sec ? tone(sec.critical_past_sla > 0, sec.high_past_sla > 0) : undefined} to="/security" />
        <StatTile label="Certificates and licences expiring in 30 days" loading={busy}
          value={data ? data.expiring_count : null}
          tone={data ? tone(data.expiring.some((e) => e.days_left <= 7), data.expiring_count > 0) : undefined} to="/licences" />
        <StatTile label="Changes that caused a problem" loading={busy}
          value={chg && chg.failure_pct !== null ? `${chg.failure_pct}%` : "No data"}
          hint={chg && chg.failure_pct !== null ? `${chg.caused_problem} of ${chg.total} changes` : chg?.reason ?? undefined}
          tone={chg && chg.failure_pct !== null ? tone(chg.failure_pct > 15, chg.failure_pct > 5) : undefined} to="/changes" />
        <StatTile label="Alert precision" loading={busy}
          value={data?.alert_quality?.precision_pct !== null && data?.alert_quality?.precision_pct !== undefined ? `${data.alert_quality.precision_pct}%` : "No data"}
          hint={data?.alert_quality && data.alert_quality.total_alerts > 0 ? `${data.alert_quality.noise_alerts} noise of ${data.alert_quality.total_alerts} (${data.alert_quality.duplicate_pct ?? 0}% folded)` : undefined}
          tone={data?.alert_quality?.precision_pct !== null && data?.alert_quality?.precision_pct !== undefined ? tone(data.alert_quality.precision_pct < 70, data.alert_quality.precision_pct < 85) : undefined} to="/alerts" />
      </div>

      {data && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(380px, 1fr))", gap: 14 }}>
          <Panel title="Availability against SLO per app">
            {data.availability.apps.length === 0 ? <NoData reason={data.availability.reason} /> : (
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                <thead><tr><th style={head}>App</th><th style={head}>Availability</th><th style={head}>Target</th><th style={head}>Error budget left</th></tr></thead>
                <tbody>
                  {data.availability.apps.map((s) => (
                    <tr key={s.app}>
                      <td style={cell}>{s.app}</td>
                      <td style={cell}>{s.sli !== null ? `${s.sli}%` : "No data"}</td>
                      <td style={cell}>{s.objective}%</td>
                      <td style={cell}>
                        {s.budget_left_pct !== null ? (
                          <StatusPill status={s.state === "ok" ? "healthy" : s.state === "warning" ? "warning" : "critical"} label={`${s.budget_left_pct}%`} />
                        ) : "-"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>

          <Panel title="Top risks to our tools" note="Same list as Problems > Full-width map > At risk, with the owner team from the inventory.">
            {data.risks.length === 0 ? <p style={{ margin: 0, fontSize: 13, color: "var(--muted)" }}>No open risks found.</p> : (
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                <thead><tr><th style={head}>Risk</th><th style={head}>Owner</th><th style={head}>Apps</th></tr></thead>
                <tbody>
                  {data.risks.map((r) => (
                    <tr key={`${r.kind}-${r.item}-${r.title}`}>
                      <td style={cell}>
                        <StatusPill status={r.severity === "high" ? "critical" : r.severity === "medium" ? "warning" : "no_data"} label={r.severity} />{" "}
                        {r.title}
                        <div style={{ fontSize: 11, color: "var(--muted)" }}>{r.detail}</div>
                      </td>
                      <td style={cell}>{r.owner || "-"}</td>
                      <td style={cell}>{r.apps.join(", ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>

          <Panel title="Where problems started" note="SENTINEL problems that affected our apps, by root cause.">
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
              <thead><tr><th style={head}>Cause</th><th style={head}>Problems</th><th style={head}>Minutes</th></tr></thead>
              <tbody>
                <tr><td style={cell}>Our tools</td><td style={cell}>{data.causes.ours.problems}</td><td style={cell}>{data.causes.ours.minutes}</td></tr>
                <tr><td style={{ ...cell, borderLeft: "3px dashed var(--warn)" }}>Shared infra (other teams)</td><td style={cell}>{data.causes.shared.problems}</td><td style={cell}>{data.causes.shared.minutes}</td></tr>
                <tr><td style={cell}>A change</td><td style={cell}>{data.causes.change.problems}</td><td style={cell}>{data.causes.change.minutes}</td></tr>
              </tbody>
            </table>
          </Panel>

          <Panel title="Response times" note={data.response.mttd_reason}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
              <tbody>
                <tr><td style={cell}>MTTA (critical alerts acknowledged)</td><td style={cell}>{mins(data.response.mtta_minutes)}</td></tr>
                <tr>
                  <td style={cell}>MTTR {data.response.mttr_source === "servicenow" ? "(P1/P2 in ServiceNow)" : data.response.mttr_source === "sentinel" ? "(SENTINEL problems)" : ""}</td>
                  <td style={cell}>{mins(data.response.mttr_minutes)}</td>
                </tr>
                <tr><td style={cell}>MTTD</td><td style={cell}>{mins(data.response.mttd_minutes)}</td></tr>
              </tbody>
            </table>
          </Panel>

          <Panel title="DR and restore tests" note={dr?.file ? `From ${dr.file}` : "Record tests in inventory/dr-tests.yaml"}>
            {data.dr.state !== "ok" ? <NoData reason={data.dr.reason} /> : (
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                <thead><tr><th style={head}>App</th><th style={head}>Last test</th><th style={head}>RTO target / got</th><th style={head}>RPO target / got</th><th style={head}>Result</th></tr></thead>
                <tbody>
                  {data.dr.apps.map((r) => (
                    <tr key={r.app}>
                      <td style={cell}>{r.app}</td>
                      <td style={cell}>{r.date ? `${r.date} (${r.kind})` : "never"}</td>
                      <td style={cell}>{r.rto_target_min !== null ? `${mins(r.rto_target_min)} / ${mins(r.rto_actual_min)}` : "-"}</td>
                      <td style={cell}>{r.rpo_target_min !== null ? `${mins(r.rpo_target_min)} / ${mins(r.rpo_actual_min)}` : "-"}</td>
                      <td style={cell}>{r.ok ? <StatusPill status="healthy" label="OK" /> : <StatusPill status="warning" label={r.reason} />}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>

          <Panel title="Certificates and licences expiring in 30 days">
            {data.expiring.length === 0 ? <p style={{ margin: 0, fontSize: 13, color: "var(--muted)" }}>Nothing expires in the next 30 days.</p> : (
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                <thead><tr><th style={head}>Item</th><th style={head}>App</th><th style={head}>Days left</th></tr></thead>
                <tbody>
                  {data.expiring.map((e) => (
                    <tr key={`${e.kind}-${e.name}-${e.app}`}>
                      <td style={cell}>{e.kind === "licence" ? "Licence" : "Certificate"}: {e.name}</td>
                      <td style={cell}>{e.app || "-"}</td>
                      <td style={cell}><StatusPill status={e.days_left <= 7 ? "critical" : "warning"} label={String(e.days_left)} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>
        </div>
      )}
    </ViewFrame>
  );
}
