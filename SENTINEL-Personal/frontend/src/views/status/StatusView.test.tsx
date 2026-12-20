import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StatusView } from "./StatusView";
import { overallBanner } from "./overall";

function renderView() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <StatusView />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("StatusView", () => {
  afterEach(() => vi.restoreAllMocks());

  it("overall banner takes the worst service", () => {
    expect(overallBanner([]).status).toBe("no_data");
    expect(overallBanner([{ status: "healthy" }, { status: "disabled" }]).text).toMatch(/operating normally/);
    expect(overallBanner([{ status: "healthy" }, { status: "warning" }]).status).toBe("warning");
    expect(overallBanner([{ status: "warning" }, { status: "critical" }]).text).toBe("1 service(s) down or badly degraded");
    expect(overallBanner([{ status: "healthy" }, { status: "no_data" }]).status).toBe("no_data");
  });

  it("shows banner, worst-first services, problems and planned maintenance", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      async () =>
        new Response(
          JSON.stringify({
            tools: [
              { app: "bitbucket", name: "Bitbucket", status: "healthy" },
              { app: "jenkins", name: "Jenkins", status: "critical" },
            ],
            current_problems: [
              { id: "p1", root: "shared/nas-emea", layer: "storage", affected_apps: ["app:jenkins"], started_at: "2026-12-17T10:00:00Z", likely_change: "CHG0001" },
            ],
            planned_maintenance: [
              { number: "CHG0002", ci: "bitbucket-db", short_description: "DB patching", planned_start: "2026-12-18T02:00:00Z" },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
    );
    renderView();
    expect(await screen.findByTestId("status-banner")).toHaveTextContent("1 service(s) down");
    const rows = screen.getAllByTestId("status-service");
    expect(rows.map((r) => r.textContent)).toEqual([expect.stringContaining("Jenkins"), expect.stringContaining("Bitbucket")]);
    const problems = screen.getByTestId("status-problems");
    expect(problems).toHaveTextContent("Current problems (1)");
    expect(problems).toHaveTextContent("Affects: Jenkins");
    expect(screen.getByRole("link", { name: "shared/nas-emea" }).getAttribute("href")).toBe("/problems?problem=p1");
    expect(screen.getByTestId("status-maintenance")).toHaveTextContent("CHG0002");
  });

  it("empty lists say so", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      async () => new Response(JSON.stringify({ tools: [], current_problems: [], planned_maintenance: [] }), { status: 200 })
    );
    renderView();
    expect(await screen.findByTestId("empty-state")).toBeTruthy();
    expect(screen.getByText("No open problems.")).toBeTruthy();
    expect(screen.getByText("Nothing planned.")).toBeTruthy();
  });
});
