import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AppPage } from "./AppPage";

describe("AppPage", () => {
  it("shows No data tile for a missing golden signal", async () => {
    vi.stubGlobal(
      "fetch",
      // Only the app detail answers; every other call fails, as the page must cope with that.
      vi.fn().mockImplementation(async (url: string) =>
        url !== "/api/apps/jenkins" ? new Response("{}", { status: 404 }) : new Response(
          JSON.stringify({
            app: "jenkins",
            name: "Jenkins",
            status: "no_data",
            golden_signals: {
              throughput: [],
              latency_p95_ms: [],
              error_rate: [],
              saturation: [],
            },
            components: [],
            recent_logs: [],
            open_alerts: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
    );

    render(
      <MemoryRouter initialEntries={["/apps/jenkins"]}>
        <Routes>
          <Route path="/apps/:app" element={<AppPage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(await screen.findByText("Jenkins")).toBeVisible();
    expect(screen.getAllByText("No data").length).toBeGreaterThan(0);
  });

  it("renders 6 pinned signals and node groups strip", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) => {
        if (url.endsWith("/key")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                app: "jenkins",
                signals: [
                  { id: "s1", title: "Queue length", unit: "items", pinned: true, value: 4, state: "healthy", sparkline: [] },
                  { id: "s2", title: "Longest wait", unit: "s", pinned: true, value: 12, state: "healthy", sparkline: [] },
                  { id: "s3", title: "Busy executors", unit: "%", pinned: true, value: 55, state: "healthy", sparkline: [] },
                  { id: "s4", title: "Agents online", unit: "%", pinned: true, value: 91, state: "warning", sparkline: [] },
                  { id: "s5", title: "Failure rate", unit: "%", pinned: true, value: 2, state: "healthy", sparkline: [] },
                  { id: "s6", title: "Controller heap", unit: "%", pinned: true, value: 60, state: "healthy", sparkline: [] },
                ],
                log_patterns: [],
                node_groups: [{ id: "win-build", name: "Win Build", expected: 200, online: 182, status: "warning" }],
              }),
              { status: 200, headers: { "Content-Type": "application/json" } }
            )
          );
        }
        return Promise.resolve(
          new Response(
            JSON.stringify({
              app: "jenkins",
              name: "Jenkins",
              status: "warning",
              golden_signals: {},
              components: [],
              recent_logs: [],
              open_alerts: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          )
        );
      })
    );

    render(
      <MemoryRouter initialEntries={["/apps/jenkins"]}>
        <Routes>
          <Route path="/apps/:app" element={<AppPage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(await screen.findByText("182 / 200 online")).toBeVisible();
    expect(screen.getByTestId("pinned-signal-s1")).toBeVisible();
    expect(screen.getByTestId("pinned-signal-s6")).toBeVisible();
  });
});
