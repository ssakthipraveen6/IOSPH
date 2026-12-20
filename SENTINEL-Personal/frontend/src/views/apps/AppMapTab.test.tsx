import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppMapTab } from "./AppMapTab";

function renderTab() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AppMapTab appId="jenkins" />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

const MAP = {
  app: "jenkins",
  at: "now",
  layers: ["component", "hosts", "shared"],
  nodes: [
    { id: "app:jenkins", kind: "app", label: "Jenkins", layer: "component", status: "critical", problem: { id: "p1", role: "affected" } },
    { id: "jenkins/controller", kind: "component", label: "Controller", layer: "component", status: "critical", problem: { id: "p1", role: "affected" } },
    { id: "shared/nas-emea", kind: "shared", label: "NAS EMEA", layer: "shared", status: "critical", problem: { id: "p1", role: "root" } },
  ],
  links: [
    { src: "app:jenkins", dst: "jenkins/controller", kind: "has", source: "yaml" },
    { src: "jenkins/controller", dst: "shared/nas-emea", kind: "uses", source: "yaml" },
  ],
};

const CHANGES = {
  app: "jenkins",
  hours: 24,
  items: [
    { source: "servicenow", at: "2026-12-17T09:00:00Z", component: null, host: null, title: "CHG0001 NAS firmware", detail: "implemented", ref: "CHG0001" },
    { source: "host_file", at: "2026-12-17T08:00:00Z", component: "jenkins/controller", host: "jen-01", title: "jenkins.xml changed", detail: "", ref: "h1" },
  ],
  counts: { servicenow: 1, host_file: 1 },
};

describe("AppMapTab first-stop features", () => {
  afterEach(() => vi.restoreAllMocks());

  it("opens with the root box selected, shows Export PNG and what changed for the selection", async () => {
    const calls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      calls.push(url);
      const body = url.includes("/what-changed") ? CHANGES : MAP;
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    renderTab();
    // Side panel opens on the root without a click.
    expect(await screen.findByText("Problem p1 (root)")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Export PNG" })).toBeTruthy();
    const panel = await screen.findByTestId("what-changed");
    await waitFor(() => expect(panel).toHaveTextContent("CHG0001 NAS firmware"));
    expect(panel).toHaveTextContent("ServiceNow");
    expect(panel).toHaveTextContent("File change");
    // A shared item is not one of the app's components, so the panel shows the whole app.
    expect(calls).toContain("/api/apps/jenkins/what-changed?hours=24");
  });

  it("with no problem nothing is selected and the whole-app panel shows", async () => {
    const calm = { ...MAP, nodes: MAP.nodes.map((n) => ({ ...n, status: "healthy", problem: undefined })) };
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      const body = url.includes("/what-changed") ? { ...CHANGES, items: [] } : calm;
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    renderTab();
    const panel = await screen.findByTestId("what-changed");
    await waitFor(() => expect(panel).toHaveTextContent("Nothing changed in the last 24 hours."));
    expect(screen.queryByText(/Problem p1/)).toBeNull();
  });
});
