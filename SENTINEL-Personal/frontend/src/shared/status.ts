import type { HealthStatus } from "./StatusPill";

/** Maps an up/down probe result to a status: true is healthy, false is critical, null is no data. */
export function upToStatus(up: boolean | null): HealthStatus {
  if (up === true) return "healthy";
  if (up === false) return "critical";
  return "no_data";
}
