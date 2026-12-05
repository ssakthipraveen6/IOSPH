import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { TimeSeries } from "./TimeSeries";

describe("TimeSeries", () => {
  it("shows No data when all series are empty", () => {
    render(<TimeSeries series={[{ label: "CPU", points: [] }]} unit="%" />);
    expect(screen.getByText("No data")).toBeVisible();
  });
});
