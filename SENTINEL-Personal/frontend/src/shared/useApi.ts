import { useCallback, useContext, useEffect, useRef } from "react";
import { QueryClientContext, keepPreviousData as tanstackKeepPreviousData, useQuery } from "@tanstack/react-query";
import { apiFetch, getEnv } from "../api/client";
import { apiKey, queryClient as defaultQueryClient } from "../api/queryClient";

export interface ApiState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  fetching: boolean;
  degraded: boolean;
  reload: () => void;
}

export interface UseApiOptions {
  staleTime?: number;
  refetchInterval?: number | false;
  keepPreviousData?: boolean;
}

/** Extract a human-readable error message from a non-2xx API response. */
export async function readApiError(resp: Response): Promise<string> {
  const body = await resp.json().catch(() => null);
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      return detail.map((item: { msg?: string }) => item.msg ?? JSON.stringify(item)).join("; ");
    }
  }
  return `HTTP ${resp.status}`;
}

/**
 * Fetch JSON from `path` with React Query caching, loading, error, degraded and reload support.
 * Passing `null` skips fetching until a parameter is ready.
 *
 * @param depsOrOptions Passing a `deps` array is deprecated; the `path` and env are the cache key.
 */
export function useApi<T = Record<string, unknown>>(
  path: string | null,
  depsOrOptions?: unknown[] | UseApiOptions
): ApiState<T> {
  const ctxClient = useContext(QueryClientContext);
  const client = ctxClient ?? defaultQueryClient;
  const opts: UseApiOptions = Array.isArray(depsOrOptions) ? {} : (depsOrOptions ?? {});
  const deps = Array.isArray(depsOrOptions) ? depsOrOptions : [];
  const env = getEnv();

  const query = useQuery<T, Error>(
    {
      queryKey: path ? apiKey(path, env) : ["api", env, null],
      enabled: path !== null,
      queryFn: async ({ signal }) => {
        const resp = await apiFetch(path!, { signal });
        if (!resp.ok) {
          throw new Error(await readApiError(resp));
        }
        return (await resp.json()) as T;
      },
      ...(opts.staleTime !== undefined ? { staleTime: opts.staleTime } : {}),
      ...(opts.refetchInterval !== undefined ? { refetchInterval: opts.refetchInterval } : {}),
      ...(opts.keepPreviousData ? { placeholderData: tanstackKeepPreviousData } : {}),
    },
    client
  );

  // Support legacy callers that pass a `deps` array to trigger refetches.
  const firstDepsRun = useRef(true);
  useEffect(() => {
    if (firstDepsRun.current) {
      firstDepsRun.current = false;
      return;
    }
    if (path !== null && deps.length > 0) {
      void query.refetch();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  const reload = useCallback(() => {
    void query.refetch();
  }, [query]);

  const data = query.data ?? null;
  const error = query.error ? query.error.message : null;
  const loading = path !== null && query.isPending;
  const fetching = path !== null && query.isFetching;
  const degraded = Boolean(
    data && typeof data === "object" && "degraded" in data && (data as { degraded?: unknown }).degraded === true
  );

  return { data, error, loading, fetching, degraded, reload };
}
