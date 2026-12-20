import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CorrelationByAppView } from "./CorrelationByAppView";

function renderWithQuery(ui: React.ReactNode, route = "/correlation") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

describe("CorrelationByAppView", () => {
  beforeEach(() => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/apps")) {
        return new Response(
          JSON.stringify({
            apps: [
              { app: "bitbucket", name: "Bitbucket", status: "healthy" },
              { app: "jenkins", name: "Jenkins", status: "critical" },
              { app: "artifactory", name: "Artifactory", status: "warning" },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/api/correlation/by-app/")) {
        const appId = url.split("/").pop() ?? "jenkins";
        return new Response(
          JSON.stringify({
            app: appId,
            status: appId === "jenkins" ? "critical" : "warning",
            role: appId === "jenkins" ? "affected" : "root",
            problems: [{ id: "p1", title: `${appId}/nas (storage)`, role: appId === "jenkins" ? "affected" : "root", alerts: 3, apps: ["jenkins", "artifactory"], confidence: 0.9 }],
            chain: { nodes: [] },
            timeline: [],
            candidates: [],
            linked_apps: [{ shared: "shared/nas-emea", apps: ["artifactory"] }],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/map")) {
        return new Response(JSON.stringify({ layers: ["component"], nodes: [], links: [] }), { status: 200 });
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });
  });

  it("orders app tabs worst-first and switches tabs on click", async () => {
    renderWithQuery(<CorrelationByAppView />);
    const tabs = await screen.findAllByRole("tab");
    expect(tabs[0]).toHaveTextContent("Jenkins");
    expect(tabs[1]).toHaveTextContent("Artifactory");
    expect(tabs[2]).toHaveTextContent("Bitbucket");

    fireEvent.click(tabs[1]);
    expect(tabs[1]).toHaveAttribute("aria-selected", "true");
  });

  it("R3: shows firing alerts when problems=0 on critical app and renders linked apps on map", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/apps")) {
        return new Response(
          JSON.stringify({
            apps: [
              { app: "jenkins", name: "Jenkins", status: "critical" },
              { app: "artifactory", name: "Artifactory", status: "warning" },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/api/correlation/by-app/")) {
        return new Response(
          JSON.stringify({
            app: "jenkins",
            status: "critical",
            role: "root",
            problems: [],
            alerts: [
              {
                id: "al-1",
                rule_id: "jvm_heap_critical",
                component_id: "jenkins/master",
                severity: "critical",
                started_at: new Date().toISOString(),
                last_value: 96.4,
              },
            ],
            chain: { nodes: [] },
            timeline: [],
            candidates: [],
            linked_apps: [{ shared: "shared/nas-emea", apps: ["artifactory"] }],
            generated_at: new Date().toISOString(),
          }),
          { status: 200 }
        );
      }
      if (url.includes("/map")) {
        return new Response(
          JSON.stringify({
            layers: ["app", "component", "shared"],
            nodes: [
              { id: "app:jenkins", kind: "app", label: "Jenkins", layer: "component", status: "critical" },
              { id: "shared:shared/nas-emea", kind: "shared", label: "shared/nas-emea", layer: "shared", status: "warning" },
            ],
            links: [{ src: "app:jenkins", dst: "shared:shared/nas-emea", source: "yaml" }],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    renderWithQuery(<CorrelationByAppView />);
    expect(await screen.findByText("Open alerts (1)")).toBeTruthy();
    expect(screen.getByText("jvm_heap_critical")).toBeTruthy();
    // Linked app added to MapCanvas
    expect(screen.getByRole("button", { name: "artifactory (warning)" })).toBeTruthy();
  });
  it("A3: critical app with no problem and no alert lists its causes and lights them on the map", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/apps")) {
        return new Response(JSON.stringify({ apps: [{ app: "jenkins", name: "Jenkins", status: "critical" }] }), { status: 200 });
      }
      if (url.includes("/api/correlation/by-app/")) {
        return new Response(
          JSON.stringify({
            app: "jenkins", status: "critical", role: "healthy", problems: [], alerts: [],
            causes: [
              { id: "jenkins/ctl-2", label: "Controller 2", kind: "component", status: "critical" },
              { id: "host:jnk-02", label: "jnk-02", kind: "host", status: "warning" },
            ],
            chain: null, timeline: [], candidates: [], linked_apps: [],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/map")) {
        return new Response(
          JSON.stringify({
            layers: ["component", "hosts"],
            nodes: [
              { id: "jenkins/ctl-2", kind: "component", label: "Controller 2", layer: "component", status: "critical" },
              { id: "jenkins/ctl-1", kind: "component", label: "Controller 1", layer: "component", status: "healthy" },
              { id: "host:jnk-02", kind: "host", label: "jnk-02", layer: "hosts", status: "warning" },
            ],
            links: [],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });
    renderWithQuery(<CorrelationByAppView />);
    const box = await screen.findByTestId("app-causes");
    expect(box).toHaveTextContent("Why jenkins is critical");
    expect(box).toHaveTextContent("Controller 2");
    expect(box).toHaveTextContent("jnk-02");
    const healthy = screen.getByRole("button", { name: "Controller 1 (healthy)" });
    expect(healthy.style.opacity).toBe("0.28");
    expect(screen.getByRole("button", { name: "Controller 2 (critical)" }).style.opacity).toBe("1");
  });
});
