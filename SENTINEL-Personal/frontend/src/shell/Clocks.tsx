import { useEffect, useState } from "react";

export const CLOCKS = [
  { label: "APAC (SG)", zone: "Asia/Singapore" },
  { label: "APAC (IN)", zone: "Asia/Kolkata" },
  { label: "EMEA (LON)", zone: "Europe/London" },
  { label: "AMER (NY)", zone: "America/New_York" },
] as const;

export function formatClock(at: Date, zone: string): string {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: zone,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(at);
  const hour = parts.find((p) => p.type === "hour")?.value ?? "00";
  const minute = parts.find((p) => p.type === "minute")?.value ?? "00";
  return `${hour}:${minute}`;
}

export function Clocks() {
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 30000);
    return () => window.clearInterval(id);
  }, []);

  return (
    <div style={{ display: "flex", gap: 10, fontSize: 11, color: "var(--muted)", whiteSpace: "nowrap", flexShrink: 0 }}>
      {CLOCKS.map((c) => (
        <div key={c.label} style={{ display: "flex", gap: 4 }}>
          <span>{c.label}</span>
          <strong style={{ color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>
            {formatClock(now, c.zone)}
          </strong>
        </div>
      ))}
    </div>
  );
}
