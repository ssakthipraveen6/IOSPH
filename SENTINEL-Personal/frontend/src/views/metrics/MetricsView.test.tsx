import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MetricsView } from "./MetricsView";

describe("MetricsView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("populates autocomplete names, runs query, toggles table and shows query error", async () => {
    (globalThis as unknown as { Path2D?: unknown }).Path2D = class {
      moveTo() {}
      lineTo() {}
      rect() {}
      arc() {}
    };
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(
      () =>
        ({
          clearRect: () => {},
          beginPath: () => {},
          moveTo: () => {},
          lineTo: () => {},
          stroke: () => {},
          fill: () => {},
          save: () => {},
          restore: () => {},
          scale: () => {},
          translate: () => {},
          setLineDash: () => {},
          fillText: () => {},
          measureText: () => ({ width: 0 }),
          clip: () => {},
          rect: () => {},
        }) as unknown as CanvasRenderingContext2D
    );
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.startsWith("/api/metrics/names")) {
        return new Response(JSON.stringify({ names: ["up", "http_requests_total"] }), { status: 200 });
      }
      if (url.startsWith("/api/dashboards")) {
        return new Response(JSON.stringify({ dashboards: [] }), { status: 200 });
      }
      if (url.includes("q=bad_query")) {
        return new Response(JSON.stringify({ detail: "Invalid PromQL" }), { status: 400 });
      }
      if (url.startsWith("/api/metrics/query")) {
        return new Response(
          JSON.stringify({
            results: [
              {
                query: "up",
                series: [
                  {
                    labels: { app: "jenkins" },
                    points: [
                      [1700000000, 1],
                      [1700000060, 1],
                    ],
                  },
                ],
              },
            ],
          }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <MetricsView />
      </MemoryRouter>
    );

    const input = await screen.findByLabelText("PromQL query");
    await waitFor(() => expect(document.querySelectorAll("#metric-names option").length).toBe(2));

    fireEvent.change(input, { target: { value: "up" } });
    fireEvent.click(screen.getByRole("button", { name: "Run" }));

    expect((await screen.findAllByText(/app=jenkins/)).length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: "Table" }));
    expect(await screen.findByText("Last value")).toBeInTheDocument();

    fireEvent.change(input, { target: { value: "bad_query" } });
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid PromQL");
  });
});
