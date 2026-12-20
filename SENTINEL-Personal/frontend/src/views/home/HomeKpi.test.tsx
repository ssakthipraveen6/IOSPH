import { MemoryRouter } from "react-router-dom";
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { HomeView } from "./HomeView";

function estate(online: number, expected: number, p1: number) {
  return {
    totals: { apps: 3, servers: 40, agents_online: online, agents_expected: expected, problems_by_priority: { P1: p1, P2: 2, P3: 0, P4: 0 } },
    apps: [{ app: "jenkins", name: "Jenkins", category: null, regions: [], status: "healthy", components: { healthy: 1 }, node_groups: [], open_problems: 0, next_expiry_days: null }],
  };
}

function mockFetch(est: unknown, boot: Record<string, unknown> = {}) {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation(async (url: string) => {
      const u = String(url);
      let body: unknown = {};
      if (u.includes("/api/estate/graph")) body = { shared: [] };
      else if (u.includes("/api/estate")) body = est;
      else if (u.includes("/api/bootstrap")) body = { user: {}, environments: [], ui_max_phase: 3, views_off: [], views_off_detail: {}, ...boot };
      else if (u.includes("/api/health")) body = { apps: [], issues: [], degraded: false };
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    })
  );
}

function renderHome() {
  return render(
    <MemoryRouter>
      <HomeView />
    </MemoryRouter>
  );
}

describe("Home KPIs and order (final plan F6)", () => {
  it("KPI tiles link to their pages and come first", async () => {
    mockFetch(estate(58, 60, 1));
    const { container } = renderHome();
    const p1 = await screen.findByTestId("problems-P1");
    expect(p1.getAttribute("href")).toBe("/problems?priority=P1");
    expect(screen.getByTestId("problems-P2").getAttribute("href")).toBe("/problems?priority=P2");
    const totals = screen.getByTestId("estate-totals");
    const hrefs = within(totals).getAllByRole("link").map((a) => a.getAttribute("href"));
    expect(hrefs).toEqual(expect.arrayContaining(["/apps", "/hosts", "/collectors?state=silent"]));
    // Order: KPIs, then "now" (abnormal + issues), then the app grid.
    const ids = Array.from(container.querySelectorAll("[data-testid]")).map((e) => e.getAttribute("data-testid"));
    expect(ids.indexOf("estate-totals")).toBeLessThan(ids.indexOf("home-now"));
    expect(ids.indexOf("home-now")).toBeLessThan(ids.indexOf("app-tile"));
  });

  it("agents tile shows percent with x of y and turns amber, then red", async () => {
    mockFetch(estate(56, 60, 0)); // 93%
    renderHome();
    const pct = await screen.findByText("93%");
    expect(screen.getByText("56 of 60")).toBeInTheDocument();
    expect(pct).toHaveStyle({ color: "var(--warn)" });
  });

  it("agents tile is red below the crit threshold from settings", async () => {
    mockFetch(estate(57, 60, 0), { agents_warn_pct: 99, agents_crit_pct: 96 }); // 95%
    renderHome();
    const pct = await screen.findByText("95%");
    await vi.waitFor(() => expect(pct).toHaveStyle({ color: "var(--crit)" }));
  });

  it("P1 badge is red only when above zero", async () => {
    mockFetch(estate(60, 60, 0));
    renderHome();
    const p1 = await screen.findByTestId("problems-P1");
    expect(p1).toHaveStyle({ color: "var(--text)" });
  });
});
