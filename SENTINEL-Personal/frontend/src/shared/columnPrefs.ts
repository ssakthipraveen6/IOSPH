/** Per-user, per-table column choice (order and hidden columns), kept in the browser. */

const PREFIX = "sentinel.columns.";

export interface ColumnPrefs {
  order: string[];
  hidden: string[];
}

function storageKey(username: string, tableId: string): string {
  return `${PREFIX}${username || "anonymous"}.${tableId}`;
}

function cleanList(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
}

export function readColumnPrefs(username: string, tableId: string): ColumnPrefs | null {
  try {
    const raw = window.localStorage.getItem(storageKey(username, tableId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { order?: unknown; hidden?: unknown };
    return { order: cleanList(parsed.order), hidden: cleanList(parsed.hidden) };
  } catch {
    return null;
  }
}

export function writeColumnPrefs(username: string, tableId: string, prefs: ColumnPrefs | null): void {
  try {
    const key = storageKey(username, tableId);
    if (prefs === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, JSON.stringify(prefs));
  } catch {
    /* storage unavailable: the choice lasts until the page reloads */
  }
}

/** Column keys in display order. Saved order first; columns the code added since keep their place
 * after the saved ones; columns the code removed are dropped. */
export function orderedKeys(keys: string[], prefs: ColumnPrefs | null): string[] {
  if (!prefs || prefs.order.length === 0) return [...keys];
  const known = new Set(keys);
  const saved = prefs.order.filter((k) => known.has(k));
  const savedSet = new Set(saved);
  return [...saved, ...keys.filter((k) => !savedSet.has(k))];
}

/** Keys to show: hidden ones removed, but never all of them. */
export function visibleKeys(keys: string[], prefs: ColumnPrefs | null): string[] {
  const ordered = orderedKeys(keys, prefs);
  const hidden = new Set(prefs?.hidden ?? []);
  const shown = ordered.filter((k) => !hidden.has(k));
  return shown.length > 0 ? shown : ordered.slice(0, 1);
}
