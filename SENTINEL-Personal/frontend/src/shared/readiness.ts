import { useContext } from "react";
import { QueryClientContext, useQuery } from "@tanstack/react-query";
import { apiFetch, getEnv } from "../api/client";
import { apiKey, queryClient as defaultQueryClient } from "../api/queryClient";
import { readApiError, useApi } from "./useApi";

export type ReadinessState = "off" | "not_configured" | "secret_missing" | "error" | "no_data" | "stale" | "ok";

export interface SourceState {
  source: string;
  label: string;
  app: string | null;
  state: ReadinessState;
  reason: string;
  fix: string;
  views: string[];
  last_data: string | null;
  demo: boolean;
}

export interface ViewReadiness {
  state: ReadinessState;
  source: string;
  label: string;
  app: string | null;
  reason: string;
}

export interface ReadinessResponse {
  generated_at: string;
  demo: boolean;
  store_down: boolean;
  sources: SourceState[];
  summary: {
    counts: Record<ReadinessState, number>;
    views: Record<string, ViewReadiness>;
    sources: Record<string, ViewReadiness>;
  };
  views_map: Record<string, string[]>;
  /** Golden-signal coverage per app (absent from older servers and in DEMO). */
  signals?: SignalCoverage[];
}

export type SignalState = "ok" | "no_data" | "needs_exporter";

export interface SignalCoverage {
  app: string;
  signal: string;
  title: string;
  metrics: string[];
  state: SignalState;
  reason: string;
  fix: string;
  source: string;
}

export const READINESS_PATH = "/api/readiness";

export const STATE_LABEL: Record<ReadinessState, string> = {
  ok: "Flowing",
  stale: "Stale",
  no_data: "No data yet",
  error: "Target fails",
  secret_missing: "Secret missing",
  not_configured: "Not configured",
  off: "Switched off",
};

/** Fetches readiness (the app shell calls this once; it refreshes every minute). */
export function useReadiness(enabled = true) {
  return useApi<ReadinessResponse>(enabled ? READINESS_PATH : null, { staleTime: 60_000, refetchInterval: 120_000 });
}

/** Reads readiness from the cache only, so a tile never starts its own request. */
export function useCachedReadiness(): ReadinessResponse | undefined {
  const client = useContext(QueryClientContext) ?? defaultQueryClient;
  // The same queryFn as useReadiness: observers share one query, and a refetch started by
  // the shell's observer must never find an observer without a queryFn.
  const { data } = useQuery<ReadinessResponse>(
    {
      queryKey: apiKey(READINESS_PATH, getEnv()),
      enabled: false,
      staleTime: Infinity,
      queryFn: async ({ signal }) => {
        const resp = await apiFetch(READINESS_PATH, { signal });
        if (!resp.ok) throw new Error(await readApiError(resp));
        return (await resp.json()) as ReadinessResponse;
      },
    },
    client
  );
  return data;
}

/** View id of a path: "/apps/jenkins" -> "apps", "/" -> "home". */
export function viewIdOf(pathname: string): string {
  const first = pathname.split("/").filter(Boolean)[0];
  return first || "home";
}

/** The first source that is not flowing among `sources`, else the view's worst source. */
export function whyEmpty(r: ReadinessResponse | undefined, viewId: string, sources?: string[]): ViewReadiness | null {
  if (!r) return null;
  if (sources && sources.length) {
    for (const id of sources) {
      const st = r.summary.sources[id];
      if (st && st.state !== "ok" && st.state !== "off") return st;
    }
    return null;
  }
  const v = r.summary.views[viewId];
  return v && v.state !== "ok" && v.state !== "off" ? v : null;
}
