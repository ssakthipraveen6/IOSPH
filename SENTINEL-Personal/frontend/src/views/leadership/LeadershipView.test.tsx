import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LeadershipSummary } from "./LeadershipSummary";
import { LeadershipView } from "./LeadershipView";
import { SharedInfraPanel } from "./SharedInfraPanel";

const SHARED = {
  days: 90,
  generated_at: "2026-12-17T12:00:00Z",
  match_window_minutes: 60,
  sources: { sentinel: "ok", servicenow: "ok", status: "ok" },
  totals: { items: 2, watched: 1, hurting_now: 1, incidents: 2, p1: 1, p2: 1, minutes: 235, apps_hit: ["artifactory", "jenkins"] },
  items: [
    {
      id: "nas-emea", name: "NAS Filer EMEA", kind: "nas_filer", owner_group: "storage", snow_ci: "CI-NAS-EMEA", enabled: true,
      off_reason: null, level: "L1", how: "Read-only NAS REST", watched: true, status: "critical", status_source: "alert",
      status_reason: "open critical alert", apps_using: ["artifactory", "jenkins"], incidents: 1, p1: 1, p2: 0, minutes: 140,
      tools: ["artifactory", "jenkins"], last_at: "2026-12-11T10:00:00Z",
    },
    {
      id: "corp-ldap", name: "Corporate LDAP", kind: "ldap", owner_group: "iam", snow_ci: "CI-IAM-LDAP", enabled: true,
      off_reason: null, level: "L0", how: "LDAP bind", watched: false, status: "no_data", status_source: "none",
      status_reason: "no check for ldap", apps_using: ["jenkins"], incidents: 1, p1: 0, p2: 1, minutes: 95,
      tools: ["jenkins"], last_at: "2026-12-02T10:00:00Z",
    },
  ],
  incidents: [
    {
      shared_id: "nas-emea", shared_name: "NAS Filer EMEA", started_at: "2026-12-11T10:00:00Z", ended_at: "2026-12-11T12:20:00Z",
      minutes: 140, priority: "P1", our_inc: "INC0100", owner_inc: "INC0200", problem_id: "prb-1", tools: ["artifactory", "jenkins"],
      what: "NAS latency high", status: "resolved", found_by: ["sentinel", "owner_inc"],
    },
    {
      shared_id: "corp-ldap", shared_name: "Corporate LDAP", started_at: "2026-12-02T10:00:00Z", ended_at: null,
      minutes: 95, priority: "P2", our_inc: null, owner_inc: "INC0300", problem_id: null, tools: ["jenkins"],
      what: "LDAP binds failing", status: "open", found_by: ["owner_inc"],
    },
  ],
};

const LEAD = {
  days: 30,
  generated_at: "2026-12-17T12:00:00Z",
  apps: ["jenkins", "artifactory"],
  sources: { servicenow: "ok" },
  availability: {
    state: "ok", reason: null, met: 1, total: 2, below: ["jenkins"],
    apps: [
      { app: "jenkins", objective: 99.9, sli: 99.5, budget_left_pct: -10, state: "critical" },
      { app: "artifactory", objective: 99.9, sli: 100, budget_left_pct: 100, state: "ok" },
    ],
  },
  incidents: { p1: 1, p2: 2, prev_p1: 0, prev_p2: 1, state: "ok", reason: null },
  response: { mtta_minutes: 7, mttr_minutes: 60, mttr_source: "servicenow", mttd_minutes: null, mttd_reason: "Not recorded yet" },
  causes: { ours: { problems: 1, minutes: 40 }, shared: { problems: 1, minutes: 95 }, change: { problems: 0, minutes: 0 }, shared_pct: 70.4 },
  changes: { total: 4, caused_problem: 1, failure_pct: 25, state: "ok", reason: null },
  dr: { state: "no_data", reason: "No inventory/dr-tests.yaml yet", file: null, ok: 0, total: 2, apps: [] },
  security: { sla_days: { critical: 15, high: 30 }, critical_open: 2, high_open: 5, critical_past_sla: 1, high_past_sla: 0, state: "ok", reason: null },
  expiring: [{ kind: "certificate", name: "artifactory.example", app: "artifactory", days_left: 5 }],
  expiring_count: 1,
  risks: [{ kind: "expiry", severity: "high", item: "artifactory", title: "Certificate expires in 5 days", detail: "renew it", due_at: null, apps: ["artifactory"], owner: "devops" }],
  shared_infra: SHARED.totals,
};

function mockApi() {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = String(input);
    const body = url.startsWith("/api/shared-infra") ? { ...SHARED, days: Number(new URL(url, "http://x").searchParams.get("days")) } : LEAD;
    return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  });
}

describe("Leadership view", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows the summary tiles and panels from /api/leadership", async () => {
    mockApi();
    render(<MemoryRouter><LeadershipSummary /></MemoryRouter>);
    expect(await screen.findByText("1 of 2")).toBeTruthy();
    expect(screen.getByText("Below: jenkins")).toBeTruthy();
    expect(screen.getByText("1 / 2")).toBeTruthy();
    expect(screen.getByText("25%")).toBeTruthy();
    expect(screen.getByText("Not recorded")).toBeTruthy();
    expect(screen.getByText("No data yet: No inventory/dr-tests.yaml yet")).toBeTruthy();
    expect(screen.getByText("Certificate expires in 5 days")).toBeTruthy();
    expect(screen.getByText("70.4% of all problem time")).toBeTruthy();
  });

  it("counts shared-infra incidents per item and filters the log by the clicked row", async () => {
    const spy = mockApi();
    render(<MemoryRouter><SharedInfraPanel /></MemoryRouter>);
    expect(await screen.findByText("NAS latency high")).toBeTruthy();
    expect(screen.getByText("LDAP binds failing")).toBeTruthy();
    expect(screen.getByText("SENTINEL + Owner INC on CI")).toBeTruthy();
    expect(screen.getByText(/Not watched yet: no check for ldap/)).toBeTruthy();

    const nasRow = screen.getByTestId("shared-row-nas-emea");
    expect(within(nasRow).getByText("1 P1")).toBeTruthy();
    fireEvent.click(nasRow);
    expect(screen.queryByText("LDAP binds failing")).toBeNull();
    expect(screen.getByText(/NAS Filer EMEA, last 90 days, 1 incidents/)).toBeTruthy();
    fireEvent.click(screen.getByText("Show all items"));
    expect(screen.getByText("LDAP binds failing")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "12 months" }));
    expect(await screen.findByText(/last 12 months/)).toBeTruthy();
    expect(spy.mock.calls.some(([u]) => String(u).includes("/api/shared-infra?days=365"))).toBe(true);
  });

  it("says when ServiceNow is not set up", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
      new Response(JSON.stringify({ ...SHARED, sources: { ...SHARED.sources, servicenow: "not_configured" } }), { status: 200 })
    );
    render(<MemoryRouter><SharedInfraPanel /></MemoryRouter>);
    expect(await screen.findByText(/ServiceNow is not set up/)).toBeTruthy();
  });

  it("opens the shared tab from the URL", async () => {
    mockApi();
    render(<MemoryRouter initialEntries={["/leadership?tab=shared"]}><LeadershipView /></MemoryRouter>);
    expect(await screen.findByText("Not ours, but affects us")).toBeTruthy();
  });
});
