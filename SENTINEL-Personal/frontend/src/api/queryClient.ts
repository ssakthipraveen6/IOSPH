import { QueryClient } from "@tanstack/react-query";
import { getEnv } from "./client";

const isTest = typeof import.meta !== "undefined" && (import.meta as { env?: { MODE?: string } }).env?.MODE === "test";
const CACHE_PREFIX = "sentinel.rq.v1.";

/** Estate tiles (Home, Infra health, Console overview) refresh this often while the tab is visible. */
export const LIVE_TILE_REFRESH_MS = 60_000;

function storageKey(env: string | null): string {
  return `${CACHE_PREFIX}${env ?? "default"}`;
}

export function makeQueryClient(): QueryClient {
  const qc = new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 60_000,
        gcTime: 10 * 60_000,
        refetchOnWindowFocus: false,
        retry: isTest ? 0 : 1,
      },
    },
  });

  if (!isTest && typeof window !== "undefined" && window.sessionStorage) {
    try {
      const raw = window.sessionStorage.getItem(storageKey(getEnv()));
      if (raw) {
        const entries = JSON.parse(raw) as Array<{ key: readonly unknown[]; data: unknown; updatedAt: number }>;
        for (const e of entries) {
          if (Array.isArray(e.key) && e.data !== undefined) {
            qc.setQueryData(e.key, e.data, { updatedAt: e.updatedAt });
          }
        }
      }
    } catch {
      // Ignore corrupt sessionStorage cache
    }

    let saveTimer: ReturnType<typeof setTimeout> | null = null;
    qc.getQueryCache().subscribe(() => {
      if (saveTimer !== null) return;
      saveTimer = setTimeout(() => {
        saveTimer = null;
        try {
          const env = getEnv();
          const items = qc
            .getQueryCache()
            .getAll()
            .filter((q) => q.state.status === "success" && Array.isArray(q.queryKey) && q.queryKey[0] === "api" && q.queryKey[1] === env)
            .slice(-80)
            .map((q) => ({ key: q.queryKey, data: q.state.data, updatedAt: q.state.dataUpdatedAt }));
          window.sessionStorage.setItem(storageKey(env), JSON.stringify(items));
        } catch {
          // Ignore quota errors
        }
      }, 1500);
    });
  }

  return qc;
}

export function clearPersistedQueryCache(env?: string | null): void {
  if (typeof window === "undefined" || !window.sessionStorage) return;
  try {
    if (env !== undefined) {
      window.sessionStorage.removeItem(storageKey(env));
    } else {
      for (let i = window.sessionStorage.length - 1; i >= 0; i--) {
        const k = window.sessionStorage.key(i);
        if (k && k.startsWith(CACHE_PREFIX)) window.sessionStorage.removeItem(k);
      }
    }
  } catch {
    // Ignore
  }
}

export const queryClient = makeQueryClient();

export function apiKey(path: string, env: string | null = getEnv()): readonly ["api", string | null, string] {
  return ["api", env, path] as const;
}
