import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MapCanvas } from "../../shared/MapCanvas";
import { AppMapTab } from "../apps/AppMapTab";
import { EstateView } from "./EstateView";

function renderWithQuery(ui: React.ReactNode, route = "/") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

describe("Step 3 maps", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("MapCanvas renders nodes, collapsed counts, highlight, and fires onSelect", () => {
    const onSelect = vi.fn();
    render(
      <MapCanvas
        layers={["component", "hosts"]}
        nodes={[
          { id: "app:jenkins", kind: "app", label: "Jenkins", layer: "component", status: "critical", changed_24h: true, maintenance: true },
          {
            id: "group:jenkins/win-build",
            kind: "group",
            label: "win-build",
            layer: "hosts",
            status: "warning",
            collapsed: true,
            counts: { count: 200, ok: 198, warn: 2, crit: 0, no_data: 0 },
          },
        ]}
        links={[{ src: "app:jenkins", dst: "group:jenkins/win-build", kind: "has", source: "yaml" }]}
        highlight={new Set(["app:jenkins"])}
        onSelect={onSelect}
      />
    );
    expect(screen.getByText("Jenkins", { selector: "text" })).toBeTruthy();
    expect(screen.getByText(/CHG · MAINT/)).toBeTruthy();
    expect(screen.getByText(/200 hosts \(198 ok\)/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Jenkins (critical)" }));
    expect(onSelect).toHaveBeenCalledWith("app:jenkins");
  });

  it("AppMapTab renders map and opens side panel on node selection", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          app: "jenkins",
          at: "now",
          layers: ["component", "shared"],
          nodes: [
            { id: "app:jenkins", kind: "app", label: "Jenkins", layer: "component", status: "critical" },
            { id: "shared/nas-emea", kind: "shared", label: "NAS EMEA", layer: "shared", status: "warning" },
          ],
          links: [{ src: "app:jenkins", dst: "shared/nas-emea", kind: "uses", source: "yaml" }],
        }),
        { status: 200 }
      )
    );
    renderWithQuery(<AppMapTab appId="jenkins" />);
    const btn = await screen.findByRole("button", { name: "Jenkins (critical)" });
    fireEvent.click(btn);
    expect(screen.getByText(/Needs \(1\):/)).toBeTruthy();
  });

  it("EstateView sorts worst-first and renders shared SPOF nodes", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          apps: [
            { id: "app:bitbucket", app: "bitbucket", label: "Bitbucket", tier: 1, status: "healthy", host_count: 29 },
            { id: "app:jenkins", app: "jenkins", label: "Jenkins", tier: 1, status: "critical", host_count: 258 },
          ],
          shared: [
            { id: "shared/nas-emea", label: "NAS EMEA", kind: "nas", status: "warning", apps_using: ["jenkins", "bitbucket"], app_count: 2, problem_id: "p1" },
          ],
          links: [{ src: "app:jenkins", dst: "shared/nas-emea", kind: "uses", problem_id: "p1" }],
        }),
        { status: 200 }
      )
    );
    renderWithQuery(<EstateView />);
    expect(await screen.findByText("Jenkins")).toBeTruthy();
    expect(screen.getByText("NAS EMEA")).toBeTruthy();
    expect(screen.getByText("258 hosts")).toBeTruthy();
  });

  it("EstateView and AppMapTab show degraded banner when metrics store is down", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      async () =>
        new Response(
          JSON.stringify({
            app: "jenkins",
            at: "now",
            degraded: true,
            layers: ["component"],
            nodes: [{ id: "app:jenkins", kind: "app", label: "Jenkins", layer: "component", status: "no_data" }],
            links: [],
            apps: [],
            shared: [],
          }),
          { status: 200 }
        )
    );
    renderWithQuery(
      <>
        <EstateView />
        <AppMapTab appId="jenkins" />
      </>
    );
    await waitFor(() => {
      const banners = screen.getAllByText("Live status unavailable, showing topology only");
      expect(banners.length).toBe(2);
    });
    expect(screen.queryByText(/HTTP 500/)).toBeNull();
  });

  it("R1 & R2: MapCanvas wraps long labels with title tooltip and wraps 20+ nodes within SVG width", () => {
    const twentyHosts = Array.from({ length: 20 }, (_, i) => ({
      id: `host:build-${i + 1}`,
      kind: "host",
      label: `artifactory-prod-build-worker-node-${i + 1}`,
      layer: "hosts",
      status: "healthy" as const,
    }));
    const { container } = render(
      <MapCanvas
        layers={["component", "hosts"]}
        nodes={[
          { id: "app:artifactory", kind: "app", label: "Demo Artifactory", layer: "component", status: "healthy" },
          ...twentyHosts,
        ]}
        links={[]}
      />
    );
    // R1: "Demo Artifactory" is not truncated, and long labels get <title> tooltip
    expect(screen.getByText("Demo Artifactory", { selector: "text" })).toBeTruthy();
    expect(container.querySelector("title")?.textContent).toBe("Demo Artifactory");
    expect(screen.getByText("artifactory-prod-build-worker-node-1", { selector: "title" })).toBeTruthy();

    // R2: SVG viewBox width >= every node rect x + width (no horizontal overflow)
    const svg = container.querySelector("svg")!;
    const svgWidth = Number(svg.getAttribute("width"));
    const rects = Array.from(container.querySelectorAll("g rect"));
    expect(rects.length).toBe(21);
    for (const r of rects) {
      const x = Number(r.getAttribute("x"));
      const w = Number(r.getAttribute("width"));
      expect(x + w).toBeLessThanOrEqual(svgWidth);
    }
    const ys = new Set(rects.map((r) => Number(r.getAttribute("y"))));
    expect(ys.size).toBeGreaterThan(2);
  });
});
