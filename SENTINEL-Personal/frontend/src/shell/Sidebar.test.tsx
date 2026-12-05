import { render, screen } from "@testing-library/react";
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
    const impact = screen.getByText("Impact map").closest("a, button");
    expect(impact).toHaveAttribute("aria-disabled", "true");
  });

  it("enables phase 2 and 3 items when maxPhase is 3", () => {
    render(
      <MemoryRouter initialEntries={["/home"]}>
        <Sidebar collapsed={false} onToggle={() => {}} maxPhase={3} />
      </MemoryRouter>
    );
    const impact = screen.getByText("Impact map").closest("a, button");
    expect(impact?.tagName).toBe("A");
  });

  it("renders all 8 agreed menu groups", () => {
    render(
      <MemoryRouter initialEntries={["/home"]}>
        <Sidebar collapsed={false} onToggle={() => {}} maxPhase={3} />
      </MemoryRouter>
    );
    for (const grp of ["Overview", "Respond", "Observe", "Investigate", "Plan & prevent", "Report", "Administer", "Demo"]) {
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
});
