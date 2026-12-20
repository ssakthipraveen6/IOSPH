import { describe, expect, it } from "vitest";
import { NAV } from "./nav";
import { VIEW_PREFETCH } from "./prefetch";

// Final plan F1 (V4): no prefetch entries for views that were merged away (they only redirect).
describe("VIEW_PREFETCH keys", () => {
  it("are all menu entries (or the status page linked from the header)", () => {
    const menu = new Set(NAV.flatMap((g) => g.items.map((i) => i.id)));
    const extra = Object.keys(VIEW_PREFETCH).filter((k) => !menu.has(k) && k !== "status");
    expect(extra).toEqual([]);
  });
});
