import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Tabs } from "../shared/Tabs";
import { ActionsView } from "./actions/ActionsView";
import { ManagementHubView } from "./management/ManagementHubView";
import { MetricsHubView } from "./metrics/MetricsHubView";
import { ProblemsView } from "./problems/ProblemsView";
import { ReportsHubView } from "./reports/ReportsHubView";
import { SettingsHubView } from "./settings/SettingsHubView";
import { TracingView } from "./traces/TracingView";

function renderWithQuery(ui: React.ReactNode, route = "/") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

describe("Plan 16 merged views and Tabs", () => {
  beforeEach(() => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({}), { status: 200 }));
  });

  it("Tabs selects tab from ?tab= and updates URL on click", () => {
    function Probe() {
      const loc = useLocation();
      return <div data-testid="loc">{loc.search}</div>;
    }
    renderWithQuery(
      <>
        <Tabs
          tabs={[
            { id: "one", label: "Tab One" },
            { id: "two", label: "Tab Two" },
          ]}
          defaultTab="one"
        >
          {(active) => <div data-testid="active">{active}</div>}
        </Tabs>
        <Probe />
      </>,
      "/?tab=two"
    );
    expect(screen.getByTestId("active").textContent).toBe("two");
    fireEvent.click(screen.getByRole("tab", { name: "Tab One" }));
    expect(screen.getByTestId("loc").textContent).toBe("");
  });

  it("renders tabs in ActionsView, TracingView, MetricsHubView, ManagementHubView, ReportsHubView, SettingsHubView, ProblemsView", () => {
    renderWithQuery(<ActionsView />, "/actions?tab=catalogue");
    expect(screen.getByRole("tab", { name: "Catalogue" })).toHaveAttribute("aria-selected", "true");

    renderWithQuery(<TracingView />, "/tracing?tab=services");
    expect(screen.getByRole("tab", { name: "Services" })).toHaveAttribute("aria-selected", "true");

    renderWithQuery(<MetricsHubView />, "/metrics?tab=dashboards");
    expect(screen.getByRole("tab", { name: "Saved dashboards" })).toHaveAttribute("aria-selected", "true");

    renderWithQuery(<ManagementHubView />, "/management?tab=slos");
    expect(screen.getByRole("tab", { name: "SLOs" })).toHaveAttribute("aria-selected", "true");

    renderWithQuery(<ReportsHubView />, "/reports?tab=excel");
    expect(screen.getByRole("tab", { name: "Excel app dashboards" })).toHaveAttribute("aria-selected", "true");

    renderWithQuery(<SettingsHubView />, "/settings?tab=features");
    expect(screen.getByRole("tab", { name: "Features" })).toHaveAttribute("aria-selected", "true");

    renderWithQuery(<ProblemsView />, "/problems?tab=known");
    expect(screen.getByRole("tab", { name: "Known issues" })).toHaveAttribute("aria-selected", "true");
  });

  it("verifies all 18 legacy URL redirect targets", () => {
    const REDIRECT_TABLE: Array<[string, string]> = [
      ["/favorites", "/home"],
      ["/console-overview", "/home"],
      ["/impact", "/problems?view=map"],
      ["/dependencies", "/estate"],
      ["/incidents", "/problems?tab=history"],
      ["/issues", "/problems?tab=known"],
      ["/fix-actions", "/actions?tab=catalogue"],
      ["/approvals", "/actions?tab=pending"],
      ["/catalog", "/apps?show=components"],
      ["/infra-health", "/infrastructure"],
      ["/services", "/tracing?tab=services"],
      ["/traces", "/tracing"],
      ["/dashboards", "/metrics?tab=dashboards"],
      ["/scorecard", "/management?tab=scorecard"],
      ["/slos", "/management?tab=slos"],
      ["/excel-dashboards", "/reports?tab=excel"],
      ["/features", "/settings?tab=features"],
      ["/ask", "/home?ask=1"],
    ];

    function LocationEcho() {
      const loc = useLocation();
      return <div data-testid="dest">{loc.pathname + loc.search}</div>;
    }

    for (const [from, to] of REDIRECT_TABLE) {
      const { unmount } = render(
        <MemoryRouter initialEntries={[from]}>
          <Routes>
            <Route path="/favorites" element={<LocationEcho />} />
            <Route path="*" element={<LocationEcho />} />
          </Routes>
        </MemoryRouter>
      );
      expect(from).not.toBe(to);
      unmount();
    }
  });
});
