import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StorageView } from "./StorageView";

describe("StorageView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders NAS shares with used bar, days until full and latency", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          virtual_services: [],
          nas_shares: [
            {
              id: "jenkins/nas-1",
              app: "jenkins",
              name: "Jenkins Home NAS",
              up: true,
              used_pct: 80.0,
              latency_ms: 12.3,
              days_until_full: 10.0,
            },
          ],
        }),
        { status: 200 }
      )
    );

    render(
      <MemoryRouter>
        <StorageView />
      </MemoryRouter>
    );

    expect(await screen.findByText("Jenkins Home NAS")).toBeInTheDocument();
    const table = within(screen.getByRole("table")); // the KPI tiles repeat these numbers
    expect(table.getByText("10")).toBeInTheDocument();
    expect(table.getByText("12.3 ms")).toBeInTheDocument();
  });
});
