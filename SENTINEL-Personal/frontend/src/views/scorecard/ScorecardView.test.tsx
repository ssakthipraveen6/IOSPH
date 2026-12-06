import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ScorecardView } from "./ScorecardView";

vi.mock("../../shared/useApi", () => ({
  useApi: () => ({
    loading: false,
    error: null,
    degraded: false,
    data: {
      products: [
        {
          app: "demo-jenkins",
          name: "Demo Jenkins",
          status: "warning",
          availability_pct: 95.0,
          p95_journey_ms: 420,
          p95_prev_ms: 500,
          change_points: 3,
          open_cves: 2,
          dominant_cause_layer: "infra",
        },
      ],
    },
  }),
}));

describe("ScorecardView", () => {
  it("renders scorecard rows with linked cells", () => {
    render(
      <MemoryRouter>
        <ScorecardView />
      </MemoryRouter>
    );
    expect(screen.getByText("Product Scorecard")).toBeTruthy();
    expect(screen.getByText("Healthy components %")).toBeTruthy();
    expect(screen.getByText("Demo Jenkins")).toBeTruthy();
    expect(screen.getByText("95%")).toBeTruthy();
    expect(screen.getByText("420 ms")).toBeTruthy();
    expect(screen.getByText("infra")).toBeTruthy();
  });
});
