import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { useTimeRange } from "./useTimeRange";

function Probe() {
  const { key } = useTimeRange();
  return <div data-testid="range">{key}</div>;
}

describe("useTimeRange", () => {
  it("defaults to 1h", () => {
    render(
      <MemoryRouter initialEntries={["/home"]}>
        <Probe />
      </MemoryRouter>
    );
    expect(screen.getByTestId("range")).toHaveTextContent("1h");
  });
});
