import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { Sidebar } from "./Sidebar";

describe("Sidebar", () => {
  it("phase 2 items are disabled", () => {
    render(
      <MemoryRouter initialEntries={["/home"]}>
        <Sidebar collapsed={false} onToggle={() => {}} />
      </MemoryRouter>
    );
    const estate = screen.getByText("Estate map").closest("a, button");
    expect(estate).toHaveAttribute("aria-disabled", "true");
  });

  it("enables phase 2 and 3 items when maxPhase is 3", () => {
    render(
      <MemoryRouter initialEntries={["/home"]}>
        <Sidebar collapsed={false} onToggle={() => {}} maxPhase={3} />
      </MemoryRouter>
    );
    const estate = screen.getByText("Estate map").closest("a, button");
    expect(estate?.tagName).toBe("A");
  });

  it("counts 33 menu entries for admin", () => {
    render(
      <MemoryRouter initialEntries={["/home"]}>
        <Sidebar collapsed={false} onToggle={() => {}} maxPhase={3} userRole="admin" />
      </MemoryRouter>
    );
    const links = screen.getAllByRole("link");
    expect(links.length).toBe(33);
  });

  it("renders all 7 agreed menu groups", () => {
    render(
      <MemoryRouter initialEntries={["/home"]}>
        <Sidebar collapsed={false} onToggle={() => {}} maxPhase={3} />
      </MemoryRouter>
    );
    for (const grp of ["Overview", "Respond", "Observe", "Investigate", "Plan & prevent", "Report", "Administer"]) {
      expect(screen.getByText(grp)).toBeTruthy();
    }
    expect(screen.getByText("Network edge (Avi)")).toBeTruthy();
    expect(screen.getByText("Storage (NAS)")).toBeTruthy();
  });

  it("hides views listed in viewsOff", () => {
    render(
      <MemoryRouter initialEntries={["/home"]}>
        <Sidebar collapsed={false} onToggle={() => {}} maxPhase={3} viewsOff={["kubernetes"]} />
      </MemoryRouter>
    );
    expect(screen.queryByText("Kubernetes")).toBeNull();
    expect(screen.getByText("Home")).toBeTruthy();
  });

  it("hides admin-only Settings link for non-admin users", () => {
    render(
      <MemoryRouter initialEntries={["/home"]}>
        <Sidebar collapsed={false} onToggle={() => {}} maxPhase={3} userRole="viewer" />
      </MemoryRouter>
    );
    expect(screen.queryByText("Settings")).toBeNull();
    expect(screen.getByText("Home")).toBeTruthy();
  });

  it("pins starred views to Favorites per user", () => {
    window.localStorage.clear();
    const { rerender } = render(
      <MemoryRouter initialEntries={["/home"]}>
        <Sidebar collapsed={false} onToggle={() => {}} maxPhase={3} username="alice" />
      </MemoryRouter>
    );
    expect(screen.queryByText("Favorites", { selector: "div" })).toBeNull();
    fireEvent.click(screen.getByLabelText("Favorite Hosts"));
    expect(screen.getAllByText("Hosts").length).toBe(2);

    rerender(
      <MemoryRouter initialEntries={["/home"]}>
        <Sidebar collapsed={false} onToggle={() => {}} maxPhase={3} username="bob" />
      </MemoryRouter>
    );
    expect(screen.getAllByText("Hosts").length).toBe(1);
  });
});
