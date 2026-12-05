import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TuningPanel, type TuningResponse } from "./TuningPanel";

const body: TuningResponse = {
  days: 90,
  verdicts: 24,
  confirmed: 18,
  rejected: 6,
  min_verdicts: 20,
  enough: true,
  accuracy: 0.75,
  weights: [
    { name: "servicenow_change", current: 5, right: 8, wrong: 0, share: 1, suggested: 7 },
    { name: "started_first", current: 2, right: 10, wrong: 6, share: 0.62, suggested: 2 },
  ],
  changes_suggested: 1,
  yaml: "weights:\n  servicenow_change: 7\n",
  missed_roots: [{ item: "shared/nas", times: 4 }],
};

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <TuningPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("TuningPanel", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows right/wrong counts, suggested weights and the YAML to paste", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify(body), { status: 200 }));
    renderPanel();
    expect(await screen.findByText("ServiceNow change just before")).toBeInTheDocument();
    expect(screen.getByText(/24 verdicts in the last 90 days: 18 right, 6 wrong/)).toBeInTheDocument();
    expect(screen.getByText(/servicenow_change: 7/)).toBeInTheDocument();
    expect(screen.getByText(/shared\/nas \(4\)/)).toBeInTheDocument();
  });

  it("explains how to get suggestions when there are no verdicts", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ ...body, verdicts: 0 }), { status: 200 }));
    renderPanel();
    expect(await screen.findByText(/No verdicts yet/)).toBeInTheDocument();
  });
});
