import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatTile } from "./StatTile";

describe("StatTile", () => {
  it("shows a skeleton instead of No data while loading", () => {
    const { container } = render(<StatTile label="Hosts" value={null} loading />);
    expect(container.querySelector("[data-skeleton]")).toBeInTheDocument();
    expect(screen.queryByText("No data")).not.toBeInTheDocument();
  });

  it("shows No data only when not loading and value is null", () => {
    render(<StatTile label="Hosts" value={null} loading={false} />);
    expect(screen.getByText("No data")).toBeInTheDocument();
  });
});
