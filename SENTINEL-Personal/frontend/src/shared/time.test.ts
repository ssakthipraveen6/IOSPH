import { afterEach, describe, expect, it } from "vitest";
import { formatTime, getTimeZone, setTimeZone, utcTitle } from "./time";

const ISO = "2026-12-19T09:50:05Z"; // 15:20:05 in India

describe("formatTime", () => {
  afterEach(() => setTimeZone("Asia/Kolkata"));

  it("shows IST by default in every mode", () => {
    expect(getTimeZone()).toBe("Asia/Kolkata");
    expect(formatTime(ISO, "short")).toBe("19 Dec, 15:20");
    expect(formatTime(ISO, "full")).toBe("19 Dec 2026, 15:20:05 IST");
    expect(formatTime(ISO, "time")).toBe("15:20");
  });

  it("follows the configured zone", () => {
    setTimeZone("UTC");
    expect(formatTime(ISO, "short")).toBe("19 Dec, 09:50");
    expect(formatTime(ISO, "full")).toBe("19 Dec 2026, 09:50:05 UTC");
  });

  it("ignores an unknown zone name", () => {
    setTimeZone("Mars/Base");
    expect(getTimeZone()).toBe("Asia/Kolkata");
  });

  it("says how long ago", () => {
    const now = new Date("2026-12-19T10:00:00Z");
    expect(formatTime("2026-12-19T09:59:50Z", "ago", now)).toBe("just now");
    expect(formatTime("2026-12-19T09:55:00Z", "ago", now)).toBe("5 min ago");
    expect(formatTime("2026-12-19T07:00:00Z", "ago", now)).toBe("3 h ago");
    expect(formatTime("2026-12-17T10:00:00Z", "ago", now)).toBe("2 d ago");
    expect(formatTime("2026-12-19T10:30:00Z", "ago", now)).toBe("in 30 min");
  });

  it("returns empty text for missing or bad values and a UTC tooltip", () => {
    expect(formatTime(null)).toBe("");
    expect(formatTime("not a time")).toBe("");
    expect(utcTitle(ISO)).toBe("2026-12-19 09:50:05 UTC");
    expect(utcTitle(undefined)).toBeUndefined();
  });
});
