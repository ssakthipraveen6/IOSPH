import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { apiKey } from "../../api/queryClient";
import { EmptyState } from "../../shared/EmptyState";
import { READINESS_PATH, type ReadinessResponse } from "../../shared/readiness";
import { ReadinessView } from "./ReadinessView";

const body: ReadinessResponse = {
  generated_at: "2026-12-05T12:00:00Z",
  demo: false,
  store_down: false,
  sources: [
    {
      source: "avi", label: "Avi virtual services", app: "jenkins", state: "not_configured",
      reason: "SENTINEL_AVI_URL is not set (Avi Controller URL)", fix: "Set SENTINEL_AVI_URL",
      views: ["network-edge"], last_data: null, demo: false,
    },
    {
      source: "url_checks", label: "URL checks", app: "jenkins", state: "ok", reason: "Last sample 30 s ago",
      fix: "", views: ["health-checks"], last_data: "2026-12-05T11:59:30Z", demo: false,
    },
  ],
  summary: {
    counts: { off: 0, not_configured: 1, secret_missing: 0, error: 0, no_data: 0, stale: 0, ok: 1 },
    views: {
      "network-edge": { state: "not_configured", source: "avi", label: "Avi virtual services", app: "jenkins", reason: "SENTINEL_AVI_URL is not set" },
    },
    sources: {
      avi: { state: "not_configured", source: "avi", label: "Avi virtual services", app: "jenkins", reason: "SENTINEL_AVI_URL is not set" },
    },
  },
  views_map: { "network-edge": ["avi"] },
};

afterEach(() => vi.unstubAllGlobals());

function withClient(ui: React.ReactNode, path = "/readiness", seed = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  if (seed) client.setQueryData(apiKey(READINESS_PATH), body);
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

describe("ReadinessView", () => {
  it("lists sources with the reason and the fix", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status: 200 })));
    withClient(<ReadinessView />);
    expect(await screen.findByText("SENTINEL_AVI_URL is not set (Avi Controller URL)")).toBeInTheDocument();
    expect(screen.getByText("Set SENTINEL_AVI_URL")).toBeInTheDocument();
    expect(screen.getAllByText("Not configured").length).toBeGreaterThan(0);
  });
});

describe("ReadinessView golden signals", () => {
  it("lists signals that need an exporter and hides the ones with data", async () => {
    const withSignals: ReadinessResponse = {
      ...body,
      signals: [
        {
          app: "bitbucket", signal: "mirror_sync_lag", title: "Mirror sync lag", metrics: ["bitbucket_mirror_sync_lag_seconds"],
          state: "needs_exporter", reason: "No SENTINEL collector writes bitbucket_mirror_sync_lag_seconds",
          fix: "Expose it from Bitbucket", source: "pack",
        },
        {
          app: "jenkins", signal: "queue", title: "Build queue", metrics: ["jenkins_queue_length"],
          state: "ok", reason: "Data arrives", fix: "", source: "pack",
        },
      ],
    };
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(withSignals), { status: 200 })));
    withClient(<ReadinessView />);
    expect(await screen.findByText("Mirror sync lag")).toBeInTheDocument();
    expect(screen.getByText("Needs exporter")).toBeInTheDocument();
    expect(screen.queryByText("Build queue")).toBeNull();
    expect(screen.getByText(/1 of 2 app signals have no data/)).toBeInTheDocument();
  });
});

describe("EmptyState", () => {
  it("says why a tile is empty from the cached readiness of its view", () => {
    withClient(<EmptyState />, "/network-edge", true);
    expect(screen.getByTestId("empty-reason")).toHaveTextContent("Avi virtual services");
    expect(screen.getByRole("link", { name: "Why and how to fix" })).toHaveAttribute("href", "/readiness?source=avi");
  });

  it("stays a plain placeholder when the view's sources are fine", () => {
    withClient(<EmptyState />, "/health-checks", true);
    expect(screen.queryByTestId("empty-reason")).toBeNull();
  });
});
