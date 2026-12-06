export interface DeltaResult {
  /** Formatted signed percentage or value delta, e.g. "+12.5%" or "-3.0%". */
  text: string;
  /** True when the direction matches higherIsBetter, false when opposite, undefined when flat/unknown. */
  good: boolean | undefined;
  /** Numeric percent change, or null when baseline is zero or non-finite. */
  pct: number | null;
}

/**
 * Compute a signed percentage delta between `now` and `prev`.
 * Returns `text: "—"` when either input is non-finite or `prev === 0`.
 */
export function delta(
  now: number,
  prev: number,
  options?: { decimals?: number; higherIsBetter?: boolean; suffix?: string },
): DeltaResult {
  const decimals = options?.decimals ?? 1;
  const higherIsBetter = options?.higherIsBetter ?? true;
  const suffix = options?.suffix ?? "%";

  if (!Number.isFinite(now) || !Number.isFinite(prev) || prev === 0) {
    return { text: "—", good: undefined, pct: null };
  }

  const pct = ((now - prev) / Math.abs(prev)) * 100;
  if (Math.abs(pct) < 0.05) {
    return { text: `0.${"0".repeat(decimals)}${suffix}`.replace(/\.$/, ""), good: undefined, pct: 0 };
  }

  const sign = pct > 0 ? "+" : "";
  const formatted = `${sign}${pct.toFixed(decimals)}${suffix}`;
  const good = pct > 0 ? higherIsBetter : !higherIsBetter;
  return { text: formatted, good, pct };
}
