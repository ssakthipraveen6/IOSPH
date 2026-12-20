import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { EstateView } from "./EstateView";

function renderWithQuery(ui: React.ReactNode, route = "/estate") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

const SAMPLE_GRAPH = {
  spof_threshold: 5,
  generated_at: new Date().toISOString(),
  apps: [
    { id: "app:bitbucket", app: "bitbucket", label: "Bitbucket", category: "scm", region: "UTC", regions: ["emea"], tier: 1, status: "healthy", host_count: 29 },
    { id: "app:jenkins", app: "jenkins", label: "Jenkins", category: "ci_cd", region: "Asia/Kolkata", regions: ["apac", "emea"], tier: 1, status: "critical", host_count: 258 },
    { id: "app:artifactory", app: "artifactory", label: "Artifactory", category: "artifact_repository", region: "UTC", regions: ["amer"], tier: 1, status: "warning", host_count: 17 },
    { id: "app:custom", app: "custom", label: "Custom App", region: "UTC", regions: ["apac"], tier: 2, status: "no_data", host_count: 2 },
  ],
  shared: [
    { id: "shared/avi-emea", label: "Avi EMEA", kind: "avi", region: "emea", status: "healthy", apps_using: ["jenkins", "bitbucket"], app_count: 17 },
    { id: "shared/nas-emea", label: "NAS EMEA", kind: "nas_filer", region: "emea", status: "warning", status_source: "derived", status_reason: "from 3 components that use it (0 critical, 1 warning)", apps_using: ["jenkins"], app_count: 10, problem_id: "p1" },
    { id: "shared/pg-core", label: "PG Core", kind: "db_cluster", region: "emea", status: "healthy", apps_using: [], app_count: 1 },
    { id: "shared/corp-ldap", label: "Corp LDAP", kind: "ldap", region: null, status: "healthy", status_source: "check", status_reason: "ldap check up", apps_using: ["jenkins"], app_count: 7 },
  ],
  links: [
    { src: "app:jenkins", dst: "shared/nas-emea", kind: "uses", source: "yaml", problem_id: "p1" },
    { src: "app:bitbucket", dst: "shared/avi-emea", kind: "uses", source: "probe" },
  ],
};

describe("Step 5 EstateView redesign", () => {
  beforeEach(() => {
    vi.spyOn(globalThis, "fetch").mockImplementation(
      async () => new Response(JSON.stringify(SAMPLE_GRAPH), { status: 200 })
    );
  });

  it("groups apps by category (with Other fallback), shows SPOF badge, legend, and blast-radius panel", async () => {
    renderWithQuery(<EstateView />);
    expect(await screen.findByText("SCM (1)")).toBeTruthy();
    expect(screen.getByText("CI/CD (1)")).toBeTruthy();
    expect(screen.getByText("Other (1)")).toBeTruthy();
    expect(screen.getByText("Artifacts & Quality (1)")).toBeTruthy();
    expect(screen.getByText("Data (PG / NAS) (2)")).toBeTruthy(); // db_cluster sits with NAS, not in Other
    expect(screen.getAllByText("SPOF").length).toBe(3);
    expect(screen.getByText("Status: from 3 components that use it (0 critical, 1 warning)")).toBeTruthy();
    expect(screen.getByTestId("estate-legend")).toHaveTextContent("Dashed = discovered");

    // Only problem link shown at rest; Show all lines reveals all
    expect(screen.getByText("Active / Highlighted Links (1)")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Show all lines"));
    expect(screen.getByText("Active / Highlighted Links (2)")).toBeTruthy();

    // Click shared item -> blast radius side panel
    fireEvent.click(screen.getByText("Avi EMEA"));
    expect(screen.getByTestId("shared-blast-panel")).toHaveTextContent("Blast radius: 17 apps");
  });

  it("switches to Matrix mode and filters by region", async () => {
    renderWithQuery(<EstateView />);
    await screen.findByText("Jenkins");

    fireEvent.click(screen.getByRole("button", { name: "Matrix" }));
    expect(screen.getByTestId("estate-matrix")).toBeTruthy();
    // A7: the cell shows the shared item's own status (not the critical app's), with a tooltip
    const cell = screen.getByRole("button", { name: "jenkins -> shared/nas-emea (warning)" });
    expect(cell.getAttribute("title")).toBe(
      "Jenkins uses NAS EMEA. Shared item: warning (from 3 components that use it (0 critical, 1 warning)). App: critical."
    );
    expect(screen.getByRole("button", { name: "jenkins -> shared/corp-ldap (healthy)" })).toBeTruthy();

    // A6: region filter uses the app's real regions list; shared items with no region stay
    fireEvent.click(screen.getByRole("button", { name: "amer" }));
    expect(screen.getByText("Artifactory")).toBeTruthy();
    expect(screen.queryByText("Jenkins")).toBeNull();
    expect(screen.queryByText("Custom App")).toBeNull();
    expect(screen.getByText("corp-ldap")).toBeTruthy();
    expect(screen.queryByText("avi-emea")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "apac" }));
    expect(screen.getByText("Jenkins")).toBeTruthy();
    expect(screen.getByText("Custom App")).toBeTruthy();
    expect(screen.queryByText("Bitbucket")).toBeNull();
  });
});
