import { describe, expect, it } from "vitest";
import { mergeTail, TAIL_MAX_LINES } from "./tail";

const l = (at: string, message = "m") => ({ at, host: "h1", message });

describe("mergeTail (F1 live tail)", () => {
  it("prepends new lines and skips ones already shown", () => {
    const shown = [l("2026-12-20T10:00:02Z"), l("2026-12-20T10:00:01Z")];
    const out = mergeTail(shown, [l("2026-12-20T10:00:03Z"), l("2026-12-20T10:00:02Z")]);
    expect(out.map((x) => x.at)).toEqual(["2026-12-20T10:00:03Z", "2026-12-20T10:00:02Z", "2026-12-20T10:00:01Z"]);
  });

  it("caps the list at 1,000 lines", () => {
    const shown = Array.from({ length: TAIL_MAX_LINES }, (_, i) => l(`2026-12-20T09:00:00Z`, `old-${i}`));
    const out = mergeTail(shown, [l("2026-12-20T10:00:00Z", "new")]);
    expect(out).toHaveLength(TAIL_MAX_LINES);
    expect(out[0].message).toBe("new");
  });

  it("returns the same list when nothing is new", () => {
    const shown = [l("2026-12-20T10:00:01Z")];
    expect(mergeTail(shown, [l("2026-12-20T10:00:01Z")])).toBe(shown);
  });
});
