import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";

export type TimeRangeKey = "15m" | "1h" | "6h" | "24h" | "7d" | "30d";

const DURATIONS_MS: Record<TimeRangeKey, number> = {
  "15m": 15 * 60_000,
  "1h": 60 * 60_000,
  "6h": 6 * 60 * 60_000,
  "24h": 24 * 60 * 60_000,
  "7d": 7 * 24 * 60 * 60_000,
  "30d": 30 * 24 * 60 * 60_000,
};

export function useTimeRange() {
  const [params, setParams] = useSearchParams();
  const raw = params.get("range") as TimeRangeKey | null;
  const key: TimeRangeKey = raw && raw in DURATIONS_MS ? raw : "1h";

  const { from, to } = useMemo(() => {
    const end = new Date();
    const start = new Date(end.getTime() - DURATIONS_MS[key]);
    return { from: start, to: end };
  }, [key]);

  function set(next: TimeRangeKey) {
    const updated = new URLSearchParams(params);
    updated.set("range", next);
    setParams(updated, { replace: true });
  }

  return { from, to, key, set };
}
