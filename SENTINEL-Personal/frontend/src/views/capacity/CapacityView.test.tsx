import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CapacityView } from "./CapacityView";

describe("CapacityView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders capacity rows, horizon picker and critical/warning status", async () => {
    const soon = new Date(Date.now() + 5 * 86400_000).toISOString();
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          horizon_days: 30,
          items: [
            {
              metric: "disk_used_pct",
              host: "jnk-ctl-01",
              mount: "/var",
              current_pct: 91.2,
              slope_pct_per_day: 1.8,
              hits_limit_at: soon,
            },
          ],
        }),
        { status: 200 }
      )
    );

    render(
      <MemoryRouter>
        <CapacityView />
      </MemoryRouter>
    );

    expect(await screen.findByText("jnk-ctl-01")).toBeInTheDocument();
    expect(screen.getByText(/\/var/)).toBeInTheDocument();
    expect(screen.getByText("Critical")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Horizon"), { target: { value: "90" } });
    await waitFor(() =>
      expect(fetchSpy.mock.calls.some(([u]) => String(u).includes("horizon_days=90"))).toBe(true)
    );
  });

  it("renders empty state when no items", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ horizon_days: 30, items: [] }), { status: 200 })
    );
    render(
      <MemoryRouter>
        <CapacityView />
      </MemoryRouter>
    );
    expect(await screen.findByText(/No capacity forecasts/i)).toBeInTheDocument();
  });
});
