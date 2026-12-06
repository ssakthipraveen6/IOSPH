import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { Skeleton } from "./Skeleton";

export type TileTone = "ok" | "warn" | "crit";

const TONE_COLOR: Record<TileTone, string> = { ok: "var(--ok)", warn: "var(--warn)", crit: "var(--crit)" };

export function StatTile({
  label,
  value,
  unit = "",
  loading = false,
  hint,
  tone,
  to,
}: {
  label: string;
  value: string | number | null | undefined;
  unit?: string;
  loading?: boolean;
  /** One plain line under the number, e.g. "58 of 59 reporting". */
  hint?: ReactNode;
  /** Colours the number and the left edge when the value needs attention. */
  tone?: TileTone;
  /** Makes the whole tile a link to its deep-analysis page. */
  to?: string;
}) {
  const body = (
    <div
      style={{
        background: "var(--panel)",
        border: "1px solid var(--line)",
        borderLeft: tone ? `3px solid ${TONE_COLOR[tone]}` : "1px solid var(--line)",
        borderRadius: 8,
        padding: 12,
        height: "100%",
        boxSizing: "border-box",
      }}
    >
      <div style={{ fontSize: 12, color: "var(--muted)" }}>{label}</div>
      <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4, color: tone ? TONE_COLOR[tone] : undefined }}>
        {loading ? (
          <Skeleton width={60} height={24} />
        ) : value === null || value === undefined ? (
          "No data"
        ) : (
          `${value}${unit}`
        )}
      </div>
      {hint && !loading ? <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 4 }}>{hint}</div> : null}
    </div>
  );
  return to ? (
    <Link to={to} style={{ color: "inherit", textDecoration: "none" }} title={`Open ${label}`}>
      {body}
    </Link>
  ) : (
    body
  );
}
