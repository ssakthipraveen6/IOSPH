import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SelfSloTable } from "./SelfSloTable";

describe("SelfSloTable", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows measured values, targets and not-measured reasons", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
      new Response(
        JSON.stringify({
          slos: [
            { id: "api_availability", title: "API availability", unit: "%", value: 99.95, target: 99.9, higher_is_better: true, status: "healthy", reason: null },
            { id: "api_p95_ms", title: "API response time", unit: "ms", value: 1500, target: 1000, higher_is_better: false, status: "warning", reason: null },
            { id: "ingest_delay_s", title: "Log ingest delay", unit: "s", value: null, target: null, higher_is_better: false, status: "unknown", reason: "not measured yet" },
          ],
        }),
        { status: 200 },
      ),
    );
    render(
      <MemoryRouter>
        <SelfSloTable />
      </MemoryRouter>,
    );
    expect(await screen.findByText("99.95 %")).toBeTruthy();
    expect(screen.getByText("≥ 99.9 %")).toBeTruthy();
    expect(screen.getByText("≤ 1000 ms")).toBeTruthy();
    expect(screen.getByText("Misses target")).toBeTruthy();
    expect(screen.getByText("not measured yet")).toBeTruthy();
  });
});
