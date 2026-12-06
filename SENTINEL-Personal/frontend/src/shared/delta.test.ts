import { describe, expect, it } from "vitest";
import { delta } from "./delta";

describe("delta", () => {
  it("computes positive and negative percentage changes", () => {
    expect(delta(120, 100)).toEqual({ text: "+20.0%", good: true, pct: 20 });
    expect(delta(80, 100)).toEqual({ text: "-20.0%", good: false, pct: -20 });
  });

  it("respects higherIsBetter=false (e.g., error rate or latency)", () => {
    const down = delta(80, 100, { higherIsBetter: false });
    expect(down.text).toBe("-20.0%");
    expect(down.good).toBe(true);

    const up = delta(120, 100, { higherIsBetter: false });
    expect(up.text).toBe("+20.0%");
    expect(up.good).toBe(false);
  });

  it("handles zero baseline and non-finite values safely", () => {
    expect(delta(10, 0)).toEqual({ text: "—", good: undefined, pct: null });
    expect(delta(Number.NaN, 10)).toEqual({ text: "—", good: undefined, pct: null });
  });

  it("treats tiny changes as flat", () => {
    const flat = delta(100.01, 100);
    expect(flat.pct).toBe(0);
    expect(flat.good).toBeUndefined();
  });
});
