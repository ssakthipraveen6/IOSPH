import { afterEach, describe, expect, it, vi } from "vitest";
import { apiFetch, getEnv, initialEnv, setEnv } from "./client";

describe("PROD/STG toggle in API calls", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.localStorage.clear();
  });

  it("sends the chosen environment with every call", async () => {
    const fetchMock = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    setEnv("staging");
    await apiFetch("/api/apps");
    const headers = (fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].headers as Headers;
    expect(headers.get("X-Sentinel-Env")).toBe("staging");
    setEnv("prod");
    await apiFetch("/api/apps");
    const headers2 = (fetchMock.mock.calls[1] as unknown as [string, RequestInit])[1].headers as Headers;
    expect(headers2.get("X-Sentinel-Env")).toBe("prod");
  });

  it("starts with the last choice only if the user may still see it", () => {
    window.localStorage.setItem("sentinel.env", "staging");
    expect(initialEnv(["prod", "staging"])).toBe("staging");
    expect(getEnv()).toBe("staging");
    expect(initialEnv(["prod"])).toBe("prod");
  });
});
