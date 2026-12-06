import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AnomaliesView } from "./AnomaliesView";

describe("AnomaliesView", () => {
  it("renders swim-lane counts, anomaly table, explain drawer, and verdict buttons", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/explain")) {
        return new Response(
          JSON.stringify({
            root_causes: [{ node: "host:demo-jnk-ctl-01", score: 8.2, evidence: "host.cpu started 5 min before" }],
            changes: [],
            log_patterns: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (url.includes("/verdict")) {
        return new Response(JSON.stringify({ z_bump: 0.5 }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(
        JSON.stringify({
          anomalies: [
            {
              id: "anom-1",
              app: "demo-jenkins",
              signal: "host.cpu",
              family: "resource",
              entity_kind: "host",
              entity: "demo-jnk-ctl-01",
              detector: "spike",
              started: "2026-12-05T10:00:00Z",
              last_seen: "2026-12-05T10:05:00Z",
              ended: null,
              peak_score: 6.4,
              confidence: "medium",
              message: "3.2x normal",
              verdict: null,
            },
          ],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AnomaliesView />
        </MemoryRouter>
      </QueryClientProvider>
    );

    await waitFor(() => expect(screen.getByText("demo-jnk-ctl-01")).toBeInTheDocument());
    fireEvent.click(screen.getByText("demo-jnk-ctl-01"));
    await waitFor(() => expect(screen.getByText("What changed?")).toBeInTheDocument());
    await waitFor(() => expect(screen.getByText(/host.cpu started 5 min before/i)).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "Not an anomaly" }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/api/anomalies/anom-1/verdict"), expect.anything())
    );
  });
});
