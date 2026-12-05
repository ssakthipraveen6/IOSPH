import { useApi } from "../../shared/useApi";
import type { HealthStatus } from "../../shared/StatusPill";

export interface AppHealthItem {
  app_id: string;
  status: HealthStatus;
  counts: Record<HealthStatus, number>;
  worst: string[];
}

export interface HealthIssue {
  component_id: string;
  status: HealthStatus;
  reason: string;
}

export interface HealthResponse {
  apps: AppHealthItem[];
  issues: HealthIssue[];
  degraded: boolean;
}

export function useHealth(pollMs = 15000) {
  return useApi<HealthResponse>("/api/health", { refetchInterval: pollMs });
}
