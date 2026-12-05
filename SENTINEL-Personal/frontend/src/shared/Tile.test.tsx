import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Tile } from "./Tile";

describe("Tile", () => {
  it("renders title and skeleton while loading", () => {
    const { container } = render(
      <Tile
        title="Open problems"
        state={{ data: null, error: null, loading: true, fetching: true, degraded: false, reload: vi.fn() }}
      >
        {() => <div>Loaded</div>}
      </Tile>
    );
    expect(screen.getByRole("heading", { name: "Open problems" })).toBeInTheDocument();
    expect(container.querySelector("[data-skeleton]")).toBeInTheDocument();
  });

  it("renders inline error and Retry button", async () => {
    const reload = vi.fn();
    render(
      <Tile
        title="Open problems"
        state={{ data: null, error: "HTTP 502", loading: false, fetching: false, degraded: false, reload }}
      >
        {() => <div>Loaded</div>}
      </Tile>
    );
    expect(screen.getByRole("alert")).toHaveTextContent("HTTP 502");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("renders EmptyState when isEmpty returns true and children when data is present", () => {
    const { rerender } = render(
      <Tile
        title="Open problems"
        empty="No open problems"
        isEmpty={(d: { items: number[] }) => d.items.length === 0}
        state={{ data: { items: [] }, error: null, loading: false, fetching: false, degraded: false, reload: vi.fn() }}
      >
        {(d) => <div>Count: {d.items.length}</div>}
      </Tile>
    );
    expect(screen.getByText("No open problems")).toBeInTheDocument();

    rerender(
      <Tile
        title="Open problems"
        empty="No open problems"
        isEmpty={(d: { items: number[] }) => d.items.length === 0}
        state={{ data: { items: [1, 2] }, error: null, loading: false, fetching: false, degraded: false, reload: vi.fn() }}
      >
        {(d) => <div>Count: {d.items.length}</div>}
      </Tile>
    );
    expect(screen.getByText("Count: 2")).toBeInTheDocument();
  });
});
