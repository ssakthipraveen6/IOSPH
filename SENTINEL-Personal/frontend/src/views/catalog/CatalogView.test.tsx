import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { CatalogView } from "./CatalogView";

vi.mock("../../shared/useApi", () => ({
  useApi: (path: string) => {
    if (path === "/api/problems") {
      return { loading: false, error: null, data: { problems: [] }, refetch: vi.fn() };
    }
    return {
      loading: false,
      error: null,
      data: {
        total_apps: 2,
        total_components: 2,
        total_hosts: 2,
        apps: [
          {
            app: "demo-jenkins",
            name: "Demo Jenkins",
            pack: "jenkins",
            owner_group: "devops",
            enabled: true,
            status: "warning",
            components: [
              {
                id: "demo-jenkins/vip",
                short_id: "vip",
                name: "Jenkins VIP",
                kind: "avi_vs",
                status: "warning",
                hosts: ["jnk-01"],
              },
            ],
          },
          {
            app: "demo-web",
            name: "Demo Web",
            pack: "web",
            owner_group: "platform",
            enabled: true,
            status: "critical",
            components: [
              {
                id: "demo-web/api",
                short_id: "api",
                name: "Web API",
                kind: "service",
                status: "critical",
                hosts: ["web-01"],
              },
            ],
          },
        ],
      },
      refetch: vi.fn(),
    };
  },
}));

describe("CatalogView", () => {
  it("renders tree, component table, host links, and Open -> links", () => {
    render(
      <MemoryRouter>
        <CatalogView />
      </MemoryRouter>
    );
    expect(screen.getByText("All Apps, Products & Components")).toBeTruthy();
    expect(screen.getAllByText("Demo Jenkins").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Jenkins VIP").length).toBeGreaterThan(0);
    expect(screen.getByText("jnk-01")).toBeTruthy();
    expect(screen.getByLabelText("Catalog navigation")).toBeTruthy();

    const openLinks = screen.getAllByRole("link", { name: "Open →" });
    expect(openLinks.length).toBe(2);
    expect(openLinks[0]).toHaveAttribute("href", "/apps/demo-jenkins/vip");
    expect(openLinks[1]).toHaveAttribute("href", "/apps/demo-web/api");
  });

  it("narrows rows when clicking status filter in the left rail", () => {
    render(
      <MemoryRouter>
        <CatalogView />
      </MemoryRouter>
    );
    fireEvent.click(screen.getByRole("button", { name: /Critical/i }));
    const openLinks = screen.getAllByRole("link", { name: "Open →" });
    expect(openLinks.length).toBe(1);
    expect(openLinks[0]).toHaveAttribute("href", "/apps/demo-web/api");
  });
});
