/** Style for text inputs and selects in filter bars and admin forms. */
export const inputStyle = {
  padding: "6px 10px",
  border: "1px solid var(--line)",
  borderRadius: 4,
  background: "var(--panel)",
  color: "var(--text)",
} as const;

/** Colour for each log level, used by the Logs page and the per-scope log panels. */
export const LOG_LEVEL_COLOR: Record<string, string> = {
  FATAL: "var(--crit)",
  ERROR: "var(--crit)",
  WARN: "var(--warn)",
  INFO: "var(--ok)",
  DEBUG: "var(--muted)",
};
