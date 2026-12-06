import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ConsoleOverviewView } from "./ConsoleOverviewView";

vi.mock("../../shared/TimeSeries", () => ({
  TimeSeries: ({ series }: { series: unknown[] }) => (
    <div data-testid="mock-timeseries">series:{series.length}</div>
  ),
}));

vi.mock("../../shared/useApi", () => ({
  useApi: () => ({
    loading: false,
    error: null,
    degraded: false,
    data: {
      env: "stg_demo",
      kpis: [{ label: "Active Apps", value: "6", sublabel: "All monitored", tone: "ok", to: "/apps" }],
      chain: [{ name: "Bitbucket", sub: "SCM", p95: "120 ms" }],
      groups: [],
      chart: { builds: [2, 3, 4], queue_wait_min: [1.2, 0.8, 0.5] },
      region_health: [{ region: "EMEA", healthy: 5, warning: 1, critical: 0 }],
    },
  }),
}));

describe("ConsoleOverviewView", () => {
  it("renders KPIs, chain, chart, and region health", () => {
    render(
      <MemoryRouter>
        <ConsoleOverviewView />
      </MemoryRouter>
    );
    expect(screen.getByText("Console overview")).toBeTruthy();
    expect(screen.getByText("Active Apps")).toBeTruthy();
    expect(screen.getByText("Bitbucket")).toBeTruthy();
    expect(screen.getByText(/Region grid/)).toBeTruthy();
  });
});
