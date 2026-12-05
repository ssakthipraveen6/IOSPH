import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { VersionsView } from "./VersionsView";

describe("VersionsView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders category tables, drift and config drift", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          categories: {
            app: [{ app: "jenkins", key: "jenkins/controller-1", version: "2.452.1", updated_at: "2026-11-29T12:00:00Z" }],
          },
          drift: [{ app: "jenkins", key: "jenkins/controller-1", category: "app", actual: "2.452.1", expected: "2.462.1" }],
          config_drift: [{ app: "jenkins", key: "jenkins/controller-1", detail: "config.xml differs" }],
        }),
        { status: 200 }
      )
    );

    render(
      <MemoryRouter>
        <VersionsView />
      </MemoryRouter>
    );

    expect((await screen.findAllByText("jenkins/controller-1")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("2.462.1").length).toBeGreaterThan(0);
    expect(screen.getByText("config.xml differs")).toBeInTheDocument();
  });

  it("renders empty state when no version facts exist", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ categories: {}, drift: [], config_drift: [] }), { status: 200 })
    );
    render(
      <MemoryRouter>
        <VersionsView />
      </MemoryRouter>
    );
    expect(await screen.findByText(/No version facts/i)).toBeInTheDocument();
  });

  it("draws the OS donut, flags drift and end of support, and filters servers by OS", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          categories: {},
          hosts: [
            { host: "w1", app: "jenkins", group: "agents", os: "Windows Server 2022", version: "21H2", build: null, eol: "ok", eol_date: "2031-10-14", drift: false, expected: null },
            { host: "w2", app: "jenkins", group: "agents", os: "Windows Server 2016", version: "1607", build: null, eol: "near", eol_date: "2027-01-12", drift: true, expected: "Windows Server 2022" },
          ],
          charts: [{ category: "os", title: "Operating systems", slices: [{ label: "Windows Server 2022", value: 1 }, { label: "Windows Server 2016", value: 1 }] }],
          drift: [{ app: "jenkins", key: "w2", category: "os", actual: "Windows Server 2016", expected: "Windows Server 2022", reasons: ["group"] }],
          eol: [{ app: "jenkins", key: "w2", product: "Windows Server 2016", version: "Windows Server 2016", state: "near", date: "2027-01-12" }],
          config_drift: [],
        }),
        { status: 200 }
      )
    );
    render(
      <MemoryRouter>
        <VersionsView />
      </MemoryRouter>
    );
    expect(await screen.findByText("Operating systems")).toBeInTheDocument();
    expect(screen.getByText("Servers (2)")).toBeInTheDocument();
    expect(screen.getByText("differs from its group")).toBeInTheDocument();
    expect(screen.getAllByText("Ends within 6 months").length).toBeGreaterThan(0);
    fireEvent.click(screen.getAllByText("Windows Server 2016:")[0]);
    expect(screen.getByText("Servers on Windows Server 2016")).toBeInTheDocument();
  });
});
