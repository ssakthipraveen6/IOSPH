import { describe, expect, it } from "vitest";
import { upToStatus } from "./status";

describe("upToStatus", () => {
  it("maps up, down and unknown", () => {
    expect(upToStatus(true)).toBe("healthy");
    expect(upToStatus(false)).toBe("critical");
    expect(upToStatus(null)).toBe("no_data");
  });
});
