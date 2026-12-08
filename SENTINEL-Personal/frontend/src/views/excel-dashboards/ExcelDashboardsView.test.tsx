import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ExcelDashboardsView } from "./ExcelDashboardsView";

function makePayload(overrides: Record<string, unknown> = {}) {
  return {
    app: "jenkins",
    updated_at: "2026-12-03T10:00:00Z",
    error: null,
    warnings: [],
    charts: [
      {
        chart: "top-failed",
        title: "Most failed",
        type: "bar",
        unit: "builds",
        x: "job",
        y: ["failed"],
        sorted_by: "failed",
        sort_dir: "desc",
        top_n: 10,
        sortable: ["job", "failed", "passed"],
        labels: ["deploy-api", "build-ui"],
        series: [{ name: "failed", values: [12, 9] }],
        rows_total: 42,
        rows_shown: 10,
        warnings: [],
      },
    ],
    ...overrides,
  };
}

describe("ExcelDashboardsView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("lists apps and loads the first one", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/excel-dashboards") {
        return new Response(
          JSON.stringify({ apps: [{ app: "jenkins", name: "Jenkins", updated_at: null, charts: ["top-failed"], error: null }] }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/excel-dashboards/jenkins")) {
        return new Response(JSON.stringify(makePayload()), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <ExcelDashboardsView />
      </MemoryRouter>
    );

    expect(await screen.findByText("Most failed")).toBeInTheDocument();
    expect(screen.getByText("deploy-api")).toBeInTheDocument();
  });

  it("changing Sort by refetches with sort_by and keeps it in the URL", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/excel-dashboards") {
        return new Response(
          JSON.stringify({ apps: [{ app: "jenkins", name: "Jenkins", updated_at: null, charts: ["top-failed"], error: null }] }),
          { status: 200 }
        );
      }
      if (url.startsWith("/api/excel-dashboards/jenkins")) {
        return new Response(JSON.stringify(makePayload()), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <ExcelDashboardsView />
      </MemoryRouter>
    );

    await screen.findByText("Most failed");
    fireEvent.change(screen.getByLabelText("Sort by"), { target: { value: "failed" } });
    fireEvent.change(screen.getByLabelText("Show top"), { target: { value: "10" } });

    await waitFor(() => {
      const calls = fetchSpy.mock.calls.map(([u]) => String(u));
      expect(calls.some((u) => u.includes("sort_by=failed") && u.includes("sort_dir=desc") && u.includes("top_n=10"))).toBe(true);
    });
  });

  it('shows "Showing 10 of 42 rows"', async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/excel-dashboards") {
        return new Response(JSON.stringify({ apps: [{ app: "jenkins", name: "Jenkins" }] }), { status: 200 });
      }
      if (url.startsWith("/api/excel-dashboards/jenkins")) {
        return new Response(JSON.stringify(makePayload()), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <ExcelDashboardsView />
      </MemoryRouter>
    );

    expect(await screen.findByText(/Showing 10 of 42 rows, sorted by failed \(descending\)/)).toBeInTheDocument();
  });

  it("shows the file error banner but still renders charts", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/excel-dashboards") {
        return new Response(JSON.stringify({ apps: [{ app: "jenkins", name: "Jenkins" }] }), { status: 200 });
      }
      if (url.startsWith("/api/excel-dashboards/jenkins")) {
        return new Response(JSON.stringify(makePayload({ error: "cannot read jenkins.xlsx" })), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <ExcelDashboardsView />
      </MemoryRouter>
    );

    expect(await screen.findByRole("status")).toHaveTextContent("cannot read jenkins.xlsx");
    expect(screen.getByText("Most failed")).toBeInTheDocument();
  });

  it("empty state names the folder doc", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ apps: [] }), { status: 200 }));

    render(
      <MemoryRouter>
        <ExcelDashboardsView />
      </MemoryRouter>
    );

    expect(await screen.findByText(/docs\/guides\/excel-dashboards\.md/)).toBeInTheDocument();
  });

  it("picks the component by type", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url === "/api/excel-dashboards") {
        return new Response(JSON.stringify({ apps: [{ app: "jenkins", name: "Jenkins" }] }), { status: 200 });
      }
      if (url.startsWith("/api/excel-dashboards/jenkins")) {
        return new Response(
          JSON.stringify(
            makePayload({
              charts: [
                makePayload().charts[0],
                {
                  chart: "summary-stat",
                  title: "Latest",
                  type: "stat",
                  unit: "%",
                  x: "job",
                  y: ["pass_rate"],
                  sorted_by: null,
                  sort_dir: "desc",
                  top_n: null,
                  sortable: ["job", "pass_rate"],
                  labels: ["deploy-api"],
                  series: [{ name: "pass_rate", values: [98] }],
                  rows_total: 1,
                  rows_shown: 1,
                  warnings: [],
                },
              ],
            })
          ),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 404 });
    });

    const { container } = render(
      <MemoryRouter>
        <ExcelDashboardsView />
      </MemoryRouter>
    );

    expect(await screen.findByText("Most failed")).toBeInTheDocument();
    expect(container.querySelector("svg rect")).toBeInTheDocument();
    expect(screen.getAllByText("pass_rate").length).toBeGreaterThan(0);
    expect(screen.getByText("98%")).toBeInTheDocument();
  });
});
