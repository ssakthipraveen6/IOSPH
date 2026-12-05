import { describe, expect, it } from "vitest";
import { CLOCKS, formatClock } from "./Clocks";

describe("Clocks", () => {
  it("London clock follows daylight saving", () => {
    expect(formatClock(new Date("2026-07-01T12:00:00Z"), "Europe/London")).toBe("13:00");
    expect(formatClock(new Date("2026-12-01T12:00:00Z"), "Europe/London")).toBe("12:00");
  });

  it("clocks are in the agreed order", () => {
    expect(CLOCKS.map((c) => c.label)).toEqual([
      "APAC (SG)",
      "APAC (IN)",
      "EMEA (LON)",
      "AMER (NY)",
    ]);
  });
});
