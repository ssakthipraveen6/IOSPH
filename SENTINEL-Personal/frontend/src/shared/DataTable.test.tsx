import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { UserContext } from "../auth/UserContext";
import { DataTable } from "./DataTable";

function LocationProbe() {
  const loc = useLocation();
  return <div data-testid="search">{loc.search}</div>;
}

describe("DataTable", () => {
  it("sorts by a column on header click and keeps sort in the URL", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/hosts"]}>
        <DataTable
          rows={[
            { name: "b-host", cpu: 10 },
            { name: "a-host", cpu: 80 },
          ]}
          columns={[
            { key: "name", label: "Host" },
            { key: "cpu", label: "CPU" },
          ]}
          defaultSort={{ key: "cpu", dir: "desc" }}
        />
        <LocationProbe />
      </MemoryRouter>
    );

    const rowsBefore = screen.getAllByRole("row").slice(1);
    expect(rowsBefore[0]).toHaveTextContent("a-host");

    await user.click(screen.getByRole("button", { name: "Host" }));
    expect(screen.getByTestId("search").textContent).toContain("sort=name");
  });

  it("renders skeleton rows while loading and paginates when pageSize is set", async () => {
    const user = userEvent.setup();
    const { container, rerender } = render(
      <MemoryRouter initialEntries={["/hosts"]}>
        <DataTable
          rows={[]}
          loading
          skeletonRows={3}
          columns={[
            { key: "name", label: "Host" },
            { key: "cpu", label: "CPU" },
          ]}
        />
      </MemoryRouter>
    );
    expect(container.querySelectorAll("[data-skeleton]").length).toBeGreaterThanOrEqual(6);

    const many = Array.from({ length: 15 }, (_, i) => ({ name: `h-${String(i + 1).padStart(2, "0")}`, cpu: i }));
    rerender(
      <MemoryRouter initialEntries={["/hosts"]}>
        <DataTable
          rows={many}
          pageSize={10}
          columns={[
            { key: "name", label: "Host" },
            { key: "cpu", label: "CPU" },
          ]}
        />
      </MemoryRouter>
    );
    expect(screen.getByText(/1–10 of 15/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByText(/11–15 of 15/)).toBeInTheDocument();
  });
});

describe("DataTable column chooser", () => {
  const rows = [{ number: "CHG1", app: "jenkins", summary: "Patch" }];
  const columns = [
    { key: "number", label: "Number" },
    { key: "app", label: "App" },
    { key: "summary", label: "Summary" },
  ];
  const headers = () => screen.getAllByRole("columnheader").map((h) => h.textContent);

  it("hides, reorders, remembers per user and resets columns", async () => {
    window.localStorage.clear();
    const user = userEvent.setup();
    const ui = (
      <UserContext.Provider value={{ username: "alice", display_name: "A", role: "viewer", environments: [] }}>
        <MemoryRouter initialEntries={["/changes"]}>
          <DataTable rows={rows} columns={columns} />
        </MemoryRouter>
      </UserContext.Provider>
    );
    const { unmount } = render(ui);
    expect(headers()).toEqual(["Number", "App", "Summary"]);
    await user.click(screen.getByRole("button", { name: "Choose columns" }));
    await user.click(screen.getByRole("checkbox", { name: "App" }));
    await user.click(screen.getByRole("button", { name: "Move Summary up" }));
    expect(headers()).toEqual(["Number", "Summary"]); // moved past the hidden App column
    await user.click(screen.getByRole("button", { name: "Move Summary up" }));
    expect(headers()).toEqual(["Summary", "Number"]);
    unmount();

    render(ui); // same user, same table: choice kept
    expect(headers()).toEqual(["Summary", "Number"]);
    expect(screen.getByRole("button", { name: "Choose columns" }).textContent).toContain("custom");
    await user.click(screen.getByRole("button", { name: "Choose columns" }));
    await user.click(screen.getByRole("button", { name: "Reset to default" }));
    expect(headers()).toEqual(["Number", "App", "Summary"]);
  });

  it("keeps at least one column and is per user", async () => {
    window.localStorage.clear();
    const user = userEvent.setup();
    render(
      <UserContext.Provider value={{ username: "bob", display_name: "B", role: "viewer", environments: [] }}>
        <MemoryRouter initialEntries={["/changes"]}>
          <DataTable rows={rows} columns={columns.slice(0, 2)} />
        </MemoryRouter>
      </UserContext.Provider>
    );
    await user.click(screen.getByRole("button", { name: "Choose columns" }));
    await user.click(screen.getByRole("checkbox", { name: "Number" }));
    await user.click(screen.getByRole("checkbox", { name: "App" }));
    expect(headers()).toEqual(["App"]);
    expect(Object.keys(window.localStorage).every((k) => k.startsWith("sentinel.columns.bob."))).toBe(true);
  });

  it("can be switched off for small fixed tables", () => {
    render(
      <MemoryRouter>
        <DataTable rows={rows} columns={columns} columnChooser={false} />
      </MemoryRouter>
    );
    expect(screen.queryByRole("button", { name: "Choose columns" })).toBeNull();
  });
});
