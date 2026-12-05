import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ServicesView } from "./ServicesView";
import { TracesView } from "./TracesView";

function renderAt(node: React.ReactNode, path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const services = {
  window_min: 60,
  services: [
    { name: "jenkins-ctl", app: "jenkins", calls: 600, errors: 6, error_pct: 1, p95_ms: 420, rate_per_min: 10 },
    { name: "artifactory", app: "artifactory", calls: 1200, errors: 0, error_pct: 0, p95_ms: 1500, rate_per_min: 20 },
  ],
  edges: [{ client: "jenkins-ctl", server: "artifactory", calls: 300, errors: 3 }],
};

const trace = {
  trace_id: "ab".repeat(16),
  started_at: "2026-12-05T10:00:00Z",
  duration_ms: 200,
  services: ["artifactory", "jenkins-ctl"],
  error: true,
  spans: [
    { span_id: "1", parent_id: "", service: "jenkins-ctl", name: "GET /job", kind: "Server", started_at: "2026-12-05T10:00:00Z", duration_ms: 200, offset_ms: 0, error: true, status_message: "downstream failed", attributes: { "http.route": "/job" } },
    { span_id: "2", parent_id: "1", service: "artifactory", name: "GET /api", kind: "Server", started_at: "2026-12-05T10:00:00.050Z", duration_ms: 100, offset_ms: 50, error: false, status_message: "", attributes: {} },
  ],
};

describe("tracing views", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lists services with their app and draws the service map", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(JSON.stringify(services), { status: 200 }));
    renderAt(<ServicesView />, "/services");
    expect(await screen.findByRole("link", { name: "jenkins" })).toHaveAttribute("href", "/apps/jenkins");
    expect(screen.getByText("1.50 s")).toBeInTheDocument();
    expect(screen.getByText(/jenkins-ctl → artifactory: 300 calls/)).toBeInTheDocument();
  });

  it("explains that tracing is off when there are no services", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(JSON.stringify({ window_min: 60, services: [], edges: [] }), { status: 200 }));
    renderAt(<ServicesView />, "/services");
    expect(await screen.findByText(/Tracing is off until an app sets tracing.enabled/)).toBeInTheDocument();
  });

  it("opens a trace as a waterfall and shows span details", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes(`/api/traces/${trace.trace_id}`)) return new Response(JSON.stringify(trace), { status: 200 });
      return new Response(JSON.stringify({ traces: [{ trace_id: trace.trace_id, service: "jenkins-ctl", operation: "GET /job", started_at: trace.started_at, duration_ms: 200, error: true, app: "jenkins" }] }), { status: 200 });
    });
    renderAt(<TracesView />, `/traces?trace=${trace.trace_id}`);
    const bars = await screen.findAllByTestId("span-bar");
    expect(bars).toHaveLength(2);
    expect(bars[1].style.left).toBe("25%");
    fireEvent.click(screen.getByText("GET /job", { selector: "span" }).closest("button")!);
    expect(screen.getByText(/downstream failed/)).toBeInTheDocument();
  });
});
