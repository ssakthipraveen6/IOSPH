import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { describe, expect, it } from "vitest";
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
