import { describe, expect, it } from "vitest";
import { keepQuery } from "./keepQuery";

describe("keepQuery", () => {
  it("keeps the old link's values and lets the target's own values win", () => {
    expect(keepQuery("/reports?tab=excel", "?app=jenkins")).toBe("/reports?tab=excel&app=jenkins");
    expect(keepQuery("/tracing", "?service=demo-artifactory")).toBe("/tracing?service=demo-artifactory");
    expect(keepQuery("/problems?tab=history", "?tab=open&id=5")).toBe("/problems?tab=history&id=5");
    expect(keepQuery("/home", "")).toBe("/home");
  });
});
