/**
 * Plain words for values the API sends as codes (final plan F5 / W1). Unknown values fall back
 * to sentence case ("pending_manager" -> "Pending manager"), so a new code never shows raw.
 */
export type LabelKind =
  | "status"
  | "approval_state"
  | "request_kind"
  | "role"
  | "verdict"
  | "problem_role"
  | "change_state"
  | "down_kind";

const LABELS: Record<LabelKind, Record<string, string>> = {
  status: {
    healthy: "Healthy",
    warning: "Warning",
    degraded: "Degraded",
    critical: "Critical",
    maintenance: "Maintenance",
    disabled: "Off",
    no_data: "No data",
    unknown: "Unknown",
    stale: "Stale",
    unreachable: "Unreachable",
    open: "Open",
    closed: "Closed",
  },
  approval_state: {
    pending: "Waiting for approval",
    pending_operator: "Waiting for operator",
    pending_manager: "Waiting for manager",
    approved: "Approved",
    rejected: "Rejected",
    running: "Running",
    done: "Done",
    failed: "Failed",
    timed_out: "Timed out",
    not_configured: "Not set up",
    sent: "Sent",
    expired: "Expired",
    cancelled: "Cancelled",
  },
  request_kind: {
    fix_action: "Fix action",
    incident: "Incident",
    emergency: "Emergency fix",
    maintenance: "Maintenance window",
  },
  role: {
    viewer: "Viewer",
    operator: "Operator",
    manager: "Manager",
    admin: "Admin",
  },
  verdict: {
    confirmed: "Confirmed",
    rejected: "Rejected",
    real: "Real issue",
    not_anomaly: "Not an anomaly",
    verified: "Fixed (checked)",
    not_recovered: "Not fixed",
    unknown: "Could not check",
  },
  problem_role: {
    root: "Likely cause",
    affected: "Affected",
    at_risk: "At risk",
  },
  change_state: {
    new: "New",
    assess: "Assess",
    authorize: "Authorize",
    scheduled: "Scheduled",
    implement: "In progress",
    review: "Review",
    closed: "Closed",
    canceled: "Cancelled",
    cancelled: "Cancelled",
  },
  down_kind: {
    no_data: "No data",
    stale: "Stale",
    unreachable: "Unreachable",
  },
};

/** "pending_manager" -> "Pending manager"; "SLO" stays "SLO". */
export function sentenceCase(value: string): string {
  const words = value.replace(/[_-]+/g, " ").trim();
  if (!words) return "";
  if (words === words.toUpperCase()) return words;
  return words.charAt(0).toUpperCase() + words.slice(1).toLowerCase();
}

export function labelFor(kind: LabelKind, value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "";
  const v = String(value);
  return LABELS[kind][v] ?? LABELS[kind][v.toLowerCase()] ?? sentenceCase(v);
}

/** For tests: every code that has its own words. */
export function knownCodes(kind: LabelKind): string[] {
  return Object.keys(LABELS[kind]);
}
