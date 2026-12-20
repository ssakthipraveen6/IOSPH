/**
 * One time format for the whole UI (final plan F5 / W2). Times are shown in the install's time
 * zone (SENTINEL_UI_TIME_ZONE, default Asia/Kolkata, sent by /api/bootstrap); a tooltip gives
 * the UTC time. API payloads and exports stay ISO UTC.
 */
export type TimeMode = "short" | "full" | "ago" | "time";

const DEFAULT_ZONE = "Asia/Kolkata";
let zone = DEFAULT_ZONE;

/** Set from /api/bootstrap. An unknown zone name is ignored (the browser would throw). */
export function setTimeZone(tz: string | null | undefined): void {
  if (!tz || tz === zone) return;
  try {
    new Intl.DateTimeFormat("en-GB", { timeZone: tz });
    zone = tz;
  } catch {
    /* keep the previous zone */
  }
}

export function getTimeZone(): string {
  return zone;
}

function toDate(value: string | number | Date | null | undefined): Date | null {
  if (value === null || value === undefined || value === "") return null;
  const d = value instanceof Date ? value : new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
}

function parts(d: Date, opts: Intl.DateTimeFormatOptions): Record<string, string> {
  const out: Record<string, string> = {};
  for (const p of new Intl.DateTimeFormat("en-GB", { timeZone: zone, hourCycle: "h23", ...opts }).formatToParts(d)) {
    out[p.type] = p.value;
  }
  return out;
}

/** Short name of the zone, for example "IST" or "UTC". */
function zoneName(d: Date): string {
  if (zone === "Asia/Kolkata") return "IST";
  return parts(d, { timeZoneName: "short" }).timeZoneName ?? zone;
}

function ago(d: Date, now: Date): string {
  const s = Math.round((now.getTime() - d.getTime()) / 1000);
  const future = s < 0;
  const a = Math.abs(s);
  let text: string;
  if (a < 45) text = "just now";
  else if (a < 3600) text = `${Math.max(1, Math.round(a / 60))} min`;
  else if (a < 86400) text = `${Math.round(a / 3600)} h`;
  else text = `${Math.round(a / 86400)} d`;
  if (text === "just now") return text;
  return future ? `in ${text}` : `${text} ago`;
}

/**
 * "short": 19 Dec, 15:20 · "full": 19 Dec 2026, 15:20:05 IST · "time": 15:20 · "ago": 5 min ago.
 * Returns "" for a missing or unreadable value.
 */
export function formatTime(
  value: string | number | Date | null | undefined,
  mode: TimeMode = "short",
  now: Date = new Date()
): string {
  const d = toDate(value);
  if (!d) return "";
  if (mode === "ago") return ago(d, now);
  const p = parts(d, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
  if (mode === "time") return `${p.hour}:${p.minute}`;
  if (mode === "full") return `${p.day} ${p.month} ${p.year}, ${p.hour}:${p.minute}:${p.second} ${zoneName(d)}`;
  return `${p.day} ${p.month}, ${p.hour}:${p.minute}`;
}

/** Tooltip text with the UTC time, e.g. "2026-12-19 09:50:05 UTC". */
export function utcTitle(value: string | number | Date | null | undefined): string | undefined {
  const d = toDate(value);
  if (!d) return undefined;
  return `${d.toISOString().slice(0, 19).replace("T", " ")} UTC`;
}
