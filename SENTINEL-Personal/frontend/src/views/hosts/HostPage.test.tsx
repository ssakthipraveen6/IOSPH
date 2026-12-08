import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { HostPage } from "./HostPage";

describe("HostPage", () => {
  it("128 cores render as a heat strip, not 128 charts", async () => {
    const cores = Array.from({ length: 128 }, (_, i) => ({ core: i, pct: i % 100 }));
    const disks = Array.from({ length: 40 }, (_, i) => ({
      mount: `/mnt/d${i}`,
      size: 1000,
      used_pct: i * 2,
      days_until_full: null,
    }));

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            host: "jnk-01",
            os: "Windows Server 2022",
            cpu_per_core: cores,
            disks,
            top_processes: [],
            services_down: [],
            logs: [],
            fix_actions: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
    );

    render(
      <MemoryRouter initialEntries={["/hosts/jnk-01"]}>
        <Routes>
          <Route path="/hosts/:host" element={<HostPage />} />
        </Routes>
      </MemoryRouter>
    );

    const strip = await screen.findByTestId("cpu-strip");
    expect(strip.children.length).toBe(128);
  });

  it("40 disks render sorted by used %", async () => {
    const disks = Array.from({ length: 40 }, (_, i) => ({
      mount: `/mnt/d${i}`,
      size: 1000,
      used_pct: i === 5 ? 99 : i,
      days_until_full: null,
    }));

    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            host: "jnk-01",
            os: "Windows Server 2022",
            cpu_per_core: [],
            disks,
            top_processes: [],
            services_down: [],
            logs: [],
            fix_actions: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
    );

    render(
      <MemoryRouter initialEntries={["/hosts/jnk-01"]}>
        <Routes>
          <Route path="/hosts/:host" element={<HostPage />} />
        </Routes>
      </MemoryRouter>
    );

    const rows = await screen.findAllByTestId("disk-row");
    expect(rows[0]).toHaveTextContent("/mnt/d5");
  });

  it("shows overall CPU note without single-bar per-core chart when cpu_per_core is null", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            host: "bb-emea-01",
            os: "Linux",
            cpu_pct: 24.5,
            cpu_per_core: null,
            disks: [],
            top_processes: [],
            services_down: [],
            logs: [],
            fix_actions: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
    );

    render(
      <MemoryRouter initialEntries={["/hosts/bb-emea-01"]}>
        <Routes>
          <Route path="/hosts/:host" element={<HostPage />} />
        </Routes>
      </MemoryRouter>
    );

    expect(await screen.findByText(/Per-core figures are not sent by the agent/i)).toBeInTheDocument();
    expect(screen.queryByTestId("cpu-strip")).not.toBeInTheDocument();
  });
});
