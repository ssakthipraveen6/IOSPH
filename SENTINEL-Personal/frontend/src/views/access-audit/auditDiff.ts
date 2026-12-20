export interface AuditDiffEntry {
  field: string;
  before: unknown;
  after: unknown;
}

/** Compute field-level changes from an audit event's detail object (`{ before, after }`). */
export function extractAuditDiff(detail: Record<string, unknown> | null | undefined): AuditDiffEntry[] {
  if (!detail) return [];
  const before = detail.before && typeof detail.before === "object" ? (detail.before as Record<string, unknown>) : {};
  const after = detail.after && typeof detail.after === "object" ? (detail.after as Record<string, unknown>) : {};
  if (!("before" in detail) && !("after" in detail)) return [];

  const keys = Array.from(new Set([...Object.keys(before), ...Object.keys(after)])).sort();
  const changes: AuditDiffEntry[] = [];
  for (const key of keys) {
    const bVal = before[key];
    const aVal = after[key];
    if (JSON.stringify(bVal) !== JSON.stringify(aVal)) {
      changes.push({ field: key, before: bVal, after: aVal });
    }
  }
  return changes;
}
