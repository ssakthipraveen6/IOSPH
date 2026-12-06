import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { InfraHealthView } from "./InfraHealthView";

vi.mock("../../shared/useApi", () => ({
  useApi: () => ({
    loading: false,
    error: null,
    data: {
      unavailable: false,
      linux: { total: 4, up: 4, avg_cpu_pct: 45, avg_mem_pct: 62, avg_disk_pct: 50 },
      windows: { total: 2, up: 2, avg_cpu_pct: 38, avg_mem_pct: 55, avg_disk_pct: 44 },
      databases: { total: 3, total_backends: 28, avg_cache_hit_ratio: 98.4 },
      kubernetes: { pods_running: 18, pods_non_running: 1 },
      avi_vips: { total: 4, up: 3, avg_response_ms: 21.5 },
      nas: { total: 2, up: 2, avg_used_pct: 72.1 },
      hosts: [
        { host: "lin-01", os: "linux", up: true, cpu_pct: 45, mem_pct: 62, disk_pct: 50, status: "healthy" },
      ],
      timeseries: { cpu: [], memory: [] },
    },
    refetch: vi.fn(),
  }),
}));

describe("InfraHealthView", () => {
  it("renders Linux, Windows, DB, K8s, Avi and NAS summary cards", () => {
    render(
      <MemoryRouter>
        <InfraHealthView />
      </MemoryRouter>
    );
    expect(screen.getByText("Infrastructure health")).toBeTruthy();
    expect(screen.getByText("4/4 up")).toBeTruthy();
    expect(screen.getByText("2/2 up")).toBeTruthy();
    expect(screen.getByText("18 running")).toBeTruthy();
    expect(screen.getByText("lin-01")).toBeTruthy();
  });
});
