import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { DependenciesView } from "./DependenciesView";

vi.mock("../../shared/useApi", () => ({
  useApi: (path: string) => {
    if (path === "/api/risks") {
      return {
        loading: false,
        error: null,
        data: { items: [{ kind: "single_point", title: "Single instance DB", apps: ["demo-jenkins"] }] },
      };
    }
    return {
      loading: false,
      error: null,
      data: {
        apps: [
          {
            app: "demo-jenkins",
            name: "Demo Jenkins",
            status: "warning",
            shared: ["shared-nas-01"],
            components: [],
          },
        ],
        shared: [{ id: "shared-nas-01", name: "Shared NAS 01", kind: "nas_share" }],
      },
    };
  },
}));

describe("DependenciesView", () => {
  it("renders dependency edges and operational risks", () => {
    render(
      <MemoryRouter>
        <DependenciesView />
      </MemoryRouter>
    );
    expect(screen.getByText("Dependencies & Blast Radius")).toBeTruthy();
    expect(screen.getByText("Demo Jenkins")).toBeTruthy();
    expect(screen.getByText("Shared NAS 01")).toBeTruthy();
    expect(screen.getByText("Single instance DB")).toBeTruthy();
  });
});
