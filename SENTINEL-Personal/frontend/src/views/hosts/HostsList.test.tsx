import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { HostsList } from "./HostsList";

vi.mock("../../shared/useApi", () => ({
  useApi: () => ({
    loading: false,
    error: null,
    data: {
      hosts: [
        {
          host: "jnk-01",
          app: "demo-jenkins",
          pool: "controller",
          os: "linux",
          site: "primary",
          status: "healthy",
          cpu_pct: 25,
          mem_pct: 40,
          worst_disk_pct: 30,
          agent_version: "0.96.0",
          not_in_inventory: false,
        },
        {
          host: "agt-01",
          app: "demo-jenkins",
          pool: "Build agents",
          os: "linux",
          site: "primary",
          status: "warning",
          cpu_pct: 88,
          mem_pct: 55,
          worst_disk_pct: 40,
          agent_version: "0.96.0",
          not_in_inventory: false,
        },
        {
          host: "bb-01",
          app: "demo-bitbucket",
          pool: "nodes",
          os: "windows",
          site: "primary",
          status: "healthy",
          cpu_pct: 20,
          mem_pct: 30,
          worst_disk_pct: 25,
          agent_version: "0.96.0",
          not_in_inventory: false,
        },
      ],
    },
  }),
}));

describe("HostsList", () => {
  it("filters by app and groups hosts by app or pool", () => {
    render(
      <MemoryRouter>
        <HostsList />
      </MemoryRouter>
    );

    expect(screen.getByText("jnk-01")).toBeTruthy();
    expect(screen.getByText("bb-01")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Filter by app"), { target: { value: "demo-jenkins" } });
    expect(screen.getByText("jnk-01")).toBeTruthy();
    expect(screen.queryByText("bb-01")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Group by Pool" }));
    expect(screen.getByText("pool: controller")).toBeTruthy();
    expect(screen.getByText("pool: Build agents")).toBeTruthy();
  });
});
