import { QueryClient } from "@tanstack/react-query";
import { getEnv } from "./client";

const isTest = typeof import.meta !== "undefined" && (import.meta as { env?: { MODE?: string } }).env?.MODE === "test";

export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        gcTime: 10 * 60_000,
        refetchOnWindowFocus: true,
        retry: isTest ? 0 : 1,
      },
    },
  });
}

export const queryClient = makeQueryClient();

export function apiKey(path: string, env: string | null = getEnv()): readonly ["api", string | null, string] {
  return ["api", env, path] as const;
}
