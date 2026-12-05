import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AlertsView } from "../alerts/AlertsView";
import { DatabasePage } from "../databases/DatabasePage";
import { HealthChecksView } from "../health-checks/HealthChecksView";
import { ImpactView } from "../impact/ImpactView";
import { InventoryView } from "../inventory/InventoryView";
import { LogsView } from "../logs/LogsView";
import { PlatformHealthView } from "../platform-health/PlatformHealthView";
import { MaintenanceView } from "./MaintenanceView";

describe("Task 9 remaining screens", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("MaintenanceView creates a new window via POST /api/maintenance", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/maintenance") && init?.method === "POST") {
        return new Response(JSON.stringify({ id: "w-1" }), { status: 200 });
      }
      return new Response(JSON.stringify({ windows: [] }), { status: 200 });
    });

    render(
      <MemoryRouter>
        <MaintenanceView />
      </MemoryRouter>
    );

    fireEvent.click(await screen.findByRole("button", { name: "New window" }));
    fireEvent.change(screen.getByLabelText("App or component"), { target: { value: "jenkins" } });
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "OS patching" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() => {
      const post = fetchSpy.mock.calls.find(([u, i]) => String(u).endsWith("/api/maintenance") && i?.method === "POST");
      expect(post).toBeTruthy();
      expect(JSON.parse(String(post?.[1]?.body))).toMatchObject({ scope: { app: "jenkins" }, reason: "OS patching" });
    });
  });

  it("LogsView renders facet chips and filters on click", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.startsWith("/api/logs/facets")) {
        return new Response(JSON.stringify({ app: [["jenkins", 4]], component: [], host: [], level: [] }), { status: 200 });
      }
      if (url.startsWith("/api/logs/volume")) {
        return new Response(JSON.stringify({ buckets: [{ at: "10:00", count: 3 }] }), { status: 200 });
      }
      return new Response(JSON.stringify({ lines: [], next_before: null }), { status: 200 });
    });

    render(
      <MemoryRouter>
        <LogsView />
      </MemoryRouter>
    );

    const chip = await screen.findByRole("button", { name: "app:jenkins (4)" });
    fireEvent.click(chip);

    await waitFor(() => {
      expect(fetchSpy.mock.calls.some(([u]) => String(u).includes("/api/logs?") && String(u).includes("app=jenkins"))).toBe(true);
    });
  });

  it("DatabasePage renders database detail", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ id: "jenkins/db", name: "Jenkins DB", series: {}, tablespaces: [], slow_statements: [] }), { status: 200 })
    );

    render(
      <MemoryRouter initialEntries={["/databases/jenkins/db"]}>
        <Routes>
          <Route path="/databases/*" element={<DatabasePage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(await screen.findByRole("heading", { name: "Jenkins DB" })).toBeInTheDocument();
  });

  it("HealthChecksView Journeys tab lists runs and the failed step's screenshot", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.startsWith("/api/apps")) {
        return new Response(JSON.stringify({ apps: [{ app: "jenkins", name: "Jenkins" }] }), { status: 200 });
      }
      if (url.startsWith("/api/journeys/jenkins")) {
        return new Response(
          JSON.stringify({
            runs: [{ journey: "login", up: false, at: "2026-12-05T08:00:00Z", duration_ms: 300, steps: [{ ok: true }, { ok: false }] }],
            failures: [{ journey: "login", run_id: "r1", step_id: "s1", step_name: "Login", error: "500", has_screenshot: true }],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify({ checks: [] }), { status: 200 });
    });

    render(
      <MemoryRouter>
        <HealthChecksView />
      </MemoryRouter>
    );

    fireEvent.click(await screen.findByRole("button", { name: "Journeys" }));
    const img = await screen.findByAltText("Screenshot for failed step Login");
    expect(img).toHaveAttribute("src", "/api/journeys/shot/r1/s1");
    expect(screen.getByText("1 of 2")).toBeInTheDocument();
  });

  it("AlertsView shows Download on-call template and InventoryView reloads", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/inbox")) {
        return new Response(
          JSON.stringify({ items: [{ id: "a1", component_id: "jenkins/db", severity: "critical", started_at: "2026-11-29T10:00:00Z" }] }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/inventory/files")) {
        return new Response(JSON.stringify({ files: [] }), { status: 200 });
      }
      if (url.endsWith("/api/inventory/reload") && init?.method === "POST") {
        return new Response(JSON.stringify({ apps: 17, components: 40, errors: [] }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <AlertsView />
        <InventoryView />
      </MemoryRouter>
    );

    expect(await screen.findByRole("link", { name: "Download on-call template" })).toHaveAttribute("href", "/api/oncall/template");
    expect(await screen.findByText("jenkins/db")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Reload now" }));
    await waitFor(() =>
      expect(fetchSpy.mock.calls.some(([u, i]) => String(u).endsWith("/api/inventory/reload") && i?.method === "POST")).toBe(true)
    );
  });

  it("PlatformHealthView runs self-check and ImpactView renders Topology and AiPanel", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/platform")) {
        return new Response(JSON.stringify({ postgres_up: true, jobs: [], breakers: [], backups: [] }), { status: 200 });
      }
      if (url.endsWith("/api/collectors")) {
        return new Response(JSON.stringify({ collectors: [{ host: "jnk-01", app: "jenkins", status: "reporting", version: "1.0", lateness_s: 5 }] }), { status: 200 });
      }
      if (url.endsWith("/api/platform/doctor")) {
        return new Response(JSON.stringify({ checks: [{ name: "db", state: "ok", detail: "connected" }] }), { status: 200 });
      }
      if (url.endsWith("/api/problems")) {
        return new Response(JSON.stringify({ problems: [{ id: "p1", root: "jenkins/db", affected_apps: ["jenkins"], at_risk_apps: ["artifactory"] }] }), { status: 200 });
      }
      if (url.endsWith("/api/topology")) {
        return new Response(JSON.stringify({ apps: [] }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <PlatformHealthView />
        <ImpactView />
      </MemoryRouter>
    );

    expect(await screen.findByText("jnk-01")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Run self-check" }));
    expect(await screen.findByText(/Self-check results/)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Explain" })).toBeInTheDocument();
  });
});
