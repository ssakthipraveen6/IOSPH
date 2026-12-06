import type { HealthStatus } from "./StatusPill";

export type KpiTone = "ok" | "warn" | "crit" | "brand" | "demo" | "neutral";

/** Maps an up/down probe result to a status: true is healthy, false is critical, null is no data. */
export function upToStatus(up: boolean | null): HealthStatus {
  if (up === true) return "healthy";
  if (up === false) return "critical";
  return "no_data";
}

/** Map a KpiTone to its CSS custom property color. */
export function toneVar(tone: KpiTone = "neutral"): string {
  switch (tone) {
    case "ok":
      return "var(--ok)";
    case "warn":
      return "var(--warn)";
    case "crit":
      return "var(--crit)";
    case "brand":
      return "var(--brand)";
    case "demo":
      return "var(--demo)";
    default:
      return "var(--line)";
  }
}
