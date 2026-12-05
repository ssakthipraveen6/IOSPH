import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CorrelationView, type CorrelationResponse } from "./CorrelationView";

const problems = {
  problems: [
    { id: "p1", status: "open", root: "host:db-01", layer: "host", confidence: 0.6, affected_apps: ["app:jenkins", "app:nexus"], at_risk_apps: ["app:sonar"], started_at: "2026-12-05T10:00:00Z" },
    { id: "p2", status: "resolved", root: "jira/url", layer: "edge", confidence: 0.6, affected_apps: ["app:jira"], at_risk_apps: [], started_at: "2026-12-04T10:00:00Z" },
  ],
  next_cursor: null,
};

const detail: CorrelationResponse = {
  problem: { ...problems.problems[0], likely_change: "CHG0042", affected_components: ["jenkins", "nexus"], folded_alerts: 2, verdict: null, actual_root: null },
  chain: {
    layers: ["Apps", "Components", "Infrastructure", "Shared services"],
    nodes: [
      { id: "app:jenkins", kind: "app", label: "Jenkins", app: "jenkins", layer: 0, role: "affected", declared: true, hidden_hosts: 0 },
      { id: "jenkins/db", kind: "component", label: "Jenkins DB", app: "jenkins", layer: 1, role: "context", declared: true, hidden_hosts: 0 },
      { id: "host:db-01", kind: "host", label: "db-01", app: null, layer: 2, role: "root", declared: true, hidden_hosts: 0 },
      { id: "group:jenkins/agents", kind: "group", label: "Agents", app: "jenkins", layer: 1, role: "context", declared: true, hidden_hosts: 194 },
    ],
    links: [
      { from: "app:jenkins", to: "jenkins/db", kind: "has", source: "yaml", last_seen: null },
      { from: "jenkins/db", to: "host:db-01", kind: "runs_on", source: "hosts_file", last_seen: null },
    ],
  },
  candidates: [
    { rank: 1, id: "host:db-01", label: "db-01", kind: "host", score: 16, reasons: ["2 alerting apps sit on host db-01 (2 of the 2 apps that use it); no alert of its own"], is_root: true },
    { rank: 2, id: "jenkins", label: "Jenkins", kind: "app", score: 2, reasons: ["started first"], is_root: false },
  ],
  timeline: [
    { at: "2026-12-05T09:40:00Z", kind: "change", item: "CI-DB", title: "CHG0042", detail: "Patch DB host (Closed)", likely_trigger: true },
    { at: "2026-12-05T10:00:00Z", kind: "alert", item: "jenkins", title: "jenkins_api_down", detail: "critical", ended_at: null },
  ],
  blast_radius: [{ app: "sonar", name: "SonarQube", via: ["db-01"] }],
};

function renderView(path = "/correlation") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <CorrelationView />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("CorrelationView", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows the chain, the scored candidates, the timeline and the blast radius of the first problem", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/problems")) return new Response(JSON.stringify(problems), { status: 200 });
      if (url.includes("/api/correlation/p1")) return new Response(JSON.stringify(detail), { status: 200 });
      return new Response("{}", { status: 404 });
    });
    renderView();

    const root = await screen.findByText("db-01", { selector: "div" });
    expect(root.closest("[data-role]")).toHaveAttribute("data-role", "root");
    expect(screen.getByText(/\+194 more servers/)).toBeInTheDocument();
    expect(screen.getByText("16.0 pts")).toBeInTheDocument();
    expect(screen.getByText(/no alert of its own/)).toBeInTheDocument();
    expect(screen.getByText("-20 min")).toBeInTheDocument();
    expect(screen.getByText(/likely trigger/)).toBeInTheDocument();
    expect(screen.getByText("SonarQube")).toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("/api/correlation/p1"))).toBe(true);
  });

  it("opens the problem named in the URL", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/problems")) return new Response(JSON.stringify(problems), { status: 200 });
      if (url.includes("/api/correlation/p2")) {
        return new Response(JSON.stringify({ ...detail, problem: { ...detail.problem, id: "p2", root: "jira/url" }, candidates: [], timeline: [], blast_radius: [] }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });
    renderView("/correlation?problem=p2");
    const list = await screen.findByRole("navigation", { name: "Problems" });
    expect(within(list).getByRole("button", { pressed: true })).toHaveTextContent("jira/url");
    expect(await screen.findByText("No candidates recorded")).toBeInTheDocument();
  });

  it("explains the empty state when there are no problems", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ problems: [], next_cursor: null }), { status: 200 }));
    renderView();
    expect(await screen.findByText("No problems in the last 30 days")).toBeInTheDocument();
  });

  it("marks the real root and sends it with the verdict", async () => {
    const posts: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (init?.method === "POST") {
        posts.push(String(init.body));
        return new Response(JSON.stringify({ id: "p1", verdict: "rejected", actual_root: "jenkins/db" }), { status: 200 });
      }
      if (url.includes("/api/problems")) return new Response(JSON.stringify(problems), { status: 200 });
      if (url.includes("/api/correlation/p1")) return new Response(JSON.stringify(detail), { status: 200 });
      return new Response("{}", { status: 404 });
    });
    renderView();
    fireEvent.click(await screen.findByRole("button", { name: "Mark the real root" }));
    fireEvent.change(screen.getByLabelText("Real root"), { target: { value: "jenkins/db" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(JSON.parse(posts[0])).toEqual({ verdict: "rejected", actual_root: "jenkins/db" });
  });

  it("lists what may break next on the At risk tab", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/api/risks")) {
        return new Response(
          JSON.stringify({
            generated_at: "2026-12-05T10:00:00Z",
            items: [
              { kind: "change", severity: "medium", item: "shared/nas", title: "Change CHG9 on NAS starts in 20 h", detail: "firmware", due_at: null, apps: ["jenkins", "artifactory"], change: "CHG9" },
            ],
            counts: { runway: 0, expiry: 0, change: 1, single_point: 0 },
            unavailable: ["runway"],
          }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 404 });
    });
    renderView("/correlation?tab=risks");
    expect(await screen.findByText("Change CHG9 on NAS starts in 20 h")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "artifactory" })).toHaveAttribute("href", "/apps/artifactory");
    expect(screen.getByText(/Not checked right now: runway/)).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "At risk" })).toHaveAttribute("aria-selected", "true");
  });
});
