import { beforeEach, describe, expect, it } from "vitest";
import { orderedKeys, readColumnPrefs, visibleKeys, writeColumnPrefs } from "./columnPrefs";

describe("column prefs", () => {
  beforeEach(() => window.localStorage.clear());

  it("keeps the code order when nothing is saved", () => {
    expect(orderedKeys(["a", "b", "c"], null)).toEqual(["a", "b", "c"]);
    expect(visibleKeys(["a", "b", "c"], null)).toEqual(["a", "b", "c"]);
  });

  it("applies saved order, drops removed columns and appends new ones", () => {
    const prefs = { order: ["c", "gone", "a"], hidden: [] };
    expect(orderedKeys(["a", "b", "c", "d"], prefs)).toEqual(["c", "a", "b", "d"]);
  });

  it("never hides every column", () => {
    expect(visibleKeys(["a", "b"], { order: [], hidden: ["a", "b"] })).toEqual(["a"]);
    expect(visibleKeys(["a", "b"], { order: ["b", "a"], hidden: ["a"] })).toEqual(["b"]);
  });

  it("is saved per user and per table, and can be reset", () => {
    writeColumnPrefs("alice", "/changes|t", { order: ["x"], hidden: ["y"] });
    expect(readColumnPrefs("alice", "/changes|t")).toEqual({ order: ["x"], hidden: ["y"] });
    expect(readColumnPrefs("bob", "/changes|t")).toBeNull();
    expect(readColumnPrefs("alice", "/other|t")).toBeNull();
    writeColumnPrefs("alice", "/changes|t", null);
    expect(readColumnPrefs("alice", "/changes|t")).toBeNull();
  });

  it("ignores broken stored values", () => {
    window.localStorage.setItem("sentinel.columns.alice.t", "{not json");
    expect(readColumnPrefs("alice", "t")).toBeNull();
  });
});
