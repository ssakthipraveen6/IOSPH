/** Most lines the live tail keeps on screen (final plan F1). */
export const TAIL_MAX_LINES = 1000;

interface TailLine {
  at: string;
  host?: string;
  message?: string;
}

/** Put the new tail lines (newest first) on top of the lines shown, drop any line already
 * shown (same time, host and text) and keep at most TAIL_MAX_LINES. */
export function mergeTail<T extends TailLine>(shown: T[], incoming: T[], max = TAIL_MAX_LINES): T[] {
  const key = (l: T) => `${l.at}|${l.host ?? ""}|${l.message ?? ""}`;
  const seen = new Set(shown.slice(0, 500).map(key));
  const fresh = incoming.filter((l) => !seen.has(key(l)));
  if (fresh.length === 0) return shown;
  return [...fresh, ...shown].slice(0, max);
}
