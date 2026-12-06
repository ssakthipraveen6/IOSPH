import { describe, expect, it } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { render, screen } from "@testing-library/react";
import { KpiStrip } from "./KpiStrip";

describe("KpiStrip", () => {
  it("renders legacy items without optional icon/delta/trend", () => {
    render(
      <MemoryRouter>
        <KpiStrip
          items={[
            { label: "Total hosts", value: 42, sublabel: "All fleets", tone: "brand" },
            { label: "Critical", value: 2, tone: "crit", to: "/hosts?status=critical" },
          ]}
        />
      </MemoryRouter>,
    );
    expect(screen.getByText("Total hosts")).toBeInTheDocument();
    expect(screen.getByText("42")).toBeInTheDocument();
    expect(screen.getByText("All fleets")).toBeInTheDocument();
    expect(screen.getByRole("link")).toHaveAttribute("href", "/hosts?status=critical");
  });

  it("renders optional icon, delta, and trend sparkline", () => {
    const { container } = render(
      <MemoryRouter>
        <KpiStrip
          items={[
            {
              label: "Latency P95",
              value: "18 ms",
              icon: <span data-testid="kpi-icon">*</span>,
              delta: "-12.0%",
              deltaGood: true,
              trend: [24, 22, 20, 19, 18],
              tone: "ok",
            },
          ]}
        />
      </MemoryRouter>,
    );
    expect(screen.getByTestId("kpi-icon")).toBeInTheDocument();
    expect(screen.getByText("-12.0%")).toBeInTheDocument();
    expect(container.querySelector("svg polyline")).toBeInTheDocument();
  });
});
