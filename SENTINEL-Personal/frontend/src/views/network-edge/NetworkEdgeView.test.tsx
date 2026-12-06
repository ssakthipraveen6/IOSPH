import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NetworkEdgeView } from "./NetworkEdgeView";

describe("NetworkEdgeView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders virtual services and navigates to app on row click", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          virtual_services: [
            {
              id: "jenkins/vip-1",
              app: "jenkins",
              name: "Jenkins VIP",
              up: true,
              pool_up: 2,
              pool_total: 3,
              p95_ms: 45.5,
              vip_vs_local_ms: 40.5,
            },
          ],
          nas_shares: [],
        }),
        { status: 200 }
      )
    );

    render(
      <MemoryRouter initialEntries={["/network-edge"]}>
        <Routes>
          <Route path="/network-edge" element={<NetworkEdgeView />} />
          <Route path="/apps/:app" element={<div>App detail target</div>} />
        </Routes>
      </MemoryRouter>
    );

    expect((await screen.findAllByText("Jenkins VIP")).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("2 / 3").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("45.5").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("+40.5 ms").length).toBeGreaterThanOrEqual(1);

    fireEvent.click(screen.getAllByText("Jenkins VIP")[0]);
    expect(await screen.findByText("App detail target")).toBeInTheDocument();
  });
});
