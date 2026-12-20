import type { HealthStatus } from "../../shared/StatusPill";

export const RANK: Record<string, number> = { critical: 4, warning: 3, no_data: 2, maintenance: 1, disabled: 0, healthy: 0 };

/** One line for the whole estate: the worst app status decides it. */
export function overallBanner(tools: Array<{ status: HealthStatus }>): { status: HealthStatus; text: string } {
  if (tools.length === 0) return { status: "no_data", text: "No services configured" };
  const bad = tools.filter((t) => t.status === "critical").length;
  const warn = tools.filter((t) => t.status === "warning").length;
  if (bad > 0) return { status: "critical", text: `${bad} service(s) down or badly degraded` };
  if (warn > 0) return { status: "warning", text: `${warn} service(s) degraded` };
  if (tools.every((t) => ["healthy", "disabled", "maintenance"].includes(t.status))) return { status: "healthy", text: "All services operating normally" };
  return { status: "no_data", text: "Some services have no data yet" };
}

