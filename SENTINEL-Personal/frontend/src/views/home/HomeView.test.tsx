import { MemoryRouter } from "react-router-dom";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { HealthStatus } from "../../shared/StatusPill";
import { HomeView } from "./HomeView";

function app(app_id: string, status: HealthStatus) {
  return {
    app_id,
    status,
    counts: { healthy: 0, warning: 0, critical: 0, no_data: 0, maintenance: 0, [status]: 1 },
    worst: [],
  };
}

describe("HomeView", () => {
  it("apps are sorted worst first", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async () =>
        new Response(
          JSON.stringify({
            apps: [app("bitbucket", "healthy"), app("jenkins", "critical"), app("nexus", "no_data")],
            issues: [],
            degraded: false,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
    );

    render(
      <MemoryRouter>
        <HomeView />
      </MemoryRouter>
    );
    const tiles = await screen.findAllByTestId("app-tile");
    expect(tiles.map((t) => t.dataset.app)).toEqual(["jenkins", "nexus", "bitbucket"]);
  });

  it("no_data is shown as No data, not Healthy", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async () =>
        new Response(
          JSON.stringify({
            apps: [app("nexus", "no_data")],
            issues: [],
            degraded: false,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
    );

    render(
      <MemoryRouter>
        <HomeView />
      </MemoryRouter>
    );
    const tile = await screen.findByTestId("app-tile");
    expect(tile).toHaveTextContent("No data");
    expect(tile).not.toHaveTextContent("Healthy");
  });

  it("degraded banner shows", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async () =>
        new Response(
          JSON.stringify({
            apps: [app("jenkins", "no_data")],
            issues: [],
            degraded: true,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
    );

    render(
      <MemoryRouter>
        <HomeView />
      </MemoryRouter>
    );
    expect(await screen.findByText("Metrics store unreachable. Health shown as no data.")).toBeVisible();
  });

  it("golden path from golden-path.yaml is shown in order with status and map links", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async (url: string) =>
        new Response(
          JSON.stringify(
            url.startsWith("/api/infra/console-overview")
              ? {
                  chain_name: "Delivery path",
                  chain: [
                    { name: "Bitbucket", sub: "scm", p95: "healthy", app: "bitbucket", status: "healthy" },
                    { name: "Jenkins", sub: "ci", p95: "critical", app: "jenkins", status: "critical" },
                    { name: "Artifactory", sub: "artifact_repository", p95: "healthy", app: "artifactory", status: "healthy" },
                  ],
                }
              : { apps: [], issues: [], degraded: false }
          ),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
    );
    render(
      <MemoryRouter>
        <HomeView />
      </MemoryRouter>
    );
    const strip = await screen.findByTestId("golden-path-order");
    expect(strip).toHaveTextContent("Golden path: Delivery path");
    const links = Array.from(strip.querySelectorAll("a"));
    expect(links.map((a) => a.getAttribute("href"))).toEqual([
      "/apps/bitbucket?tab=map",
      "/apps/jenkins?tab=map",
      "/apps/artifactory?tab=map",
    ]);
    expect(strip.textContent).toMatch(/Bitbucket.*→.*Jenkins.*Critical.*→.*Artifactory/);
  });
});
