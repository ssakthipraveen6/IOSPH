import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { BarChart } from "./BarChart";

describe("BarChart", () => {
  it("renders bars in the given order", () => {
    const { container } = render(
      <BarChart
        labels={["deploy-api", "build-ui"]}
        series={[{ name: "failed", values: [12, 9] }]}
        unit="builds"
      />
    );
    const texts = Array.from(container.querySelectorAll("svg text")).map((t) => t.textContent?.trim());
    expect(texts[0]).toBe("deploy-api");
    expect(texts).toContain("build-ui");
    expect(texts.indexOf("deploy-api")).toBeLessThan(texts.indexOf("build-ui"));
  });

  it('null shows "no data"', () => {
    render(
      <BarChart
        labels={["lint"]}
        series={[{ name: "failed", values: [null] }]}
      />
    );
    expect(screen.getByText("no data")).toBeInTheDocument();
  });
});
