import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useApi } from "./useApi";

describe("useApi", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("does nothing when path is null", () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const { result } = renderHook(() => useApi<{ ok: boolean }>(null));
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(result.current.loading).toBe(false);
    expect(result.current.data).toBeNull();
    expect(result.current.error).toBeNull();
    expect(result.current.degraded).toBe(false);
  });

  it("loads JSON on 200 and exposes degraded when flagged", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ items: [1, 2], degraded: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    const { result } = renderHook(() => useApi<{ items: number[]; degraded?: boolean }>("/api/test"));
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.data).toEqual({ items: [1, 2], degraded: true });
    expect(result.current.error).toBeNull();
    expect(result.current.degraded).toBe(true);
  });

  it("surfaces detail on 404 response", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "Cluster not found" }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      })
    );
    const { result } = renderHook(() => useApi("/api/missing"));
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.data).toBeNull();
    expect(result.current.error).toBe("Cluster not found");
    expect(result.current.degraded).toBe(false);
  });

  it("falls back to HTTP status when body has no detail", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("boom", { status: 502 }));
    const { result } = renderHook(() => useApi("/api/bad-gateway"));
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.error).toBe("HTTP 502");
  });

  it("captures network errors", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error("Network down"));
    const { result } = renderHook(() => useApi("/api/down"));
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.error).toBe("Network down");
    expect(result.current.data).toBeNull();
  });

  it("re-fetches when reload is called", async () => {
    let calls = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      calls += 1;
      return new Response(JSON.stringify({ count: calls }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    const { result } = renderHook(() => useApi<{ count: number }>("/api/count"));
    await waitFor(() => expect(result.current.data?.count).toBe(1));
    await act(async () => {
      result.current.reload();
    });
    await waitFor(() => expect(result.current.data?.count).toBe(2));
  });

  it("reuses cached data on remount without a second fetch", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    const first = renderHook(() => useApi<{ ok: boolean }>("/api/cached-hit"));
    await waitFor(() => expect(first.result.current.loading).toBe(false));
    first.unmount();

    const second = renderHook(() => useApi<{ ok: boolean }>("/api/cached-hit"));
    expect(second.result.current.loading).toBe(false);
    expect(second.result.current.data).toEqual({ ok: true });
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });

  it("includes env in the query key so switching env fetches again", async () => {
    const { setEnv } = await import("../api/client");
    setEnv("prod");
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );
    const r1 = renderHook(() => useApi<{ ok: boolean }>("/api/env-key"));
    await waitFor(() => expect(r1.result.current.loading).toBe(false));
    r1.unmount();

    setEnv("staging");
    const r2 = renderHook(() => useApi<{ ok: boolean }>("/api/env-key"));
    await waitFor(() => expect(r2.result.current.loading).toBe(false));
    expect(fetchSpy).toHaveBeenCalledTimes(2);
  });

  it("keeps last good data when a background refetch fails", async () => {
    let fail = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      if (fail) {
        return new Response(JSON.stringify({ detail: "Temporary failure" }), {
          status: 503,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    const { result } = renderHook(() => useApi<{ ok: boolean }>("/api/keep-good"));
    await waitFor(() => expect(result.current.data).toEqual({ ok: true }));

    fail = true;
    await act(async () => {
      result.current.reload();
    });
    await waitFor(() => expect(result.current.error).toBe("Temporary failure"));
    expect(result.current.data).toEqual({ ok: true });
  });
});
