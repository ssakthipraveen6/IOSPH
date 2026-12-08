import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DashboardPage } from "./DashboardPage";
import { DashboardsView } from "./DashboardsView";

describe("Dashboards", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders dashboard list and hides Edit for non-owner", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/dashboards")) {
        return new Response(
          JSON.stringify({
            dashboards: [
              {
                id: "d1",
                title: "Ops Overview",
                owner: "alice",
                shared: true,
                panels: [
                  { title: "Up line", queries: ["up"], kind: "line", unit: "" },
                  { title: "Up stat", queries: ["up"], kind: "stat", unit: "%" },
                  { title: "Up table", queries: ["up"], kind: "table", unit: "" },
                ],
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/auth/me")) {
        return new Response(JSON.stringify({ user: { username: "viewer1", role: "viewer" } }), { status: 200 });
      }
      if (url.startsWith("/api/metrics/query")) {
        return new Response(
          JSON.stringify({
            results: [{ query: "up", series: [{ labels: { app: "jenkins" }, points: [[1700000000, 99]] }] }],
          }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <DashboardsView />
      </MemoryRouter>
    );
    expect(await screen.findByRole("link", { name: "Ops Overview" })).toBeInTheDocument();

    render(
      <MemoryRouter initialEntries={["/dashboards/d1"]}>
        <Routes>
          <Route path="/dashboards/:id" element={<DashboardPage />} />
        </Routes>
      </MemoryRouter>
    );
    expect(await screen.findByText("Up line")).toBeInTheDocument();
    expect(screen.getByText("Up stat")).toBeInTheDocument();
    expect(screen.getByText("Up table")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  });

  it("lets owner edit and save panels via PUT", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/dashboards")) {
        return new Response(
          JSON.stringify({
            dashboards: [
              {
                id: "d1",
                title: "Ops Overview",
                owner: "alice",
                shared: true,
                panels: [{ title: "Up stat", queries: ["up"], kind: "stat", unit: "" }],
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/auth/me")) {
        return new Response(JSON.stringify({ user: { username: "alice", role: "operator" } }), { status: 200 });
      }
      if (url.startsWith("/api/metrics/query")) {
        return new Response(JSON.stringify({ results: [] }), { status: 200 });
      }
      if (url.endsWith("/api/dashboards/d1") && init?.method === "PUT") {
        return new Response(JSON.stringify({ id: "d1", title: "Ops Overview" }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter initialEntries={["/dashboards/d1"]}>
        <Routes>
          <Route path="/dashboards/:id" element={<DashboardPage />} />
        </Routes>
      </MemoryRouter>
    );

    fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("New panel title"), { target: { value: "Latency" } });
    fireEvent.change(screen.getByLabelText("New panel query"), { target: { value: "http_ms" } });
    fireEvent.click(screen.getByRole("button", { name: "Add panel" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      const putCall = fetchSpy.mock.calls.find(([u, i]) => String(u).endsWith("/api/dashboards/d1") && i?.method === "PUT");
      expect(putCall).toBeTruthy();
      const body = JSON.parse(String(putCall?.[1]?.body));
      expect(body.panels).toHaveLength(2);
      expect(body.panels[1]).toEqual({ title: "Latency", queries: ["http_ms"], kind: "line", unit: "" });
    });
  });

  it("shows 409 conflict message when creating a duplicate dashboard title", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/dashboards") && init?.method === "POST") {
        return new Response(JSON.stringify({ detail: "A dashboard with this title already exists" }), { status: 409 });
      }
      if (url.endsWith("/api/dashboards")) {
        return new Response(JSON.stringify({ dashboards: [{ id: "d1", title: "Ops Overview", owner: "alice", shared: false, panels: [] }] }), { status: 200 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <DashboardsView />
      </MemoryRouter>
    );
    expect(await screen.findByRole("link", { name: "Ops Overview" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "New dashboard" }));
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Ops Overview" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(await screen.findByText(/A dashboard with this title already exists/i)).toBeInTheDocument();
  });
});
