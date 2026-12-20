import { useEffect, useState } from "react";
import { toneVar } from "../shared/status";
import { getTheme, toggleTheme as switchTheme } from "../shared/theme";
import { formatTime } from "../shared/time";

interface ServiceUnavailablePageProps {
  onRetry: () => void;
  endpoint?: string;
}

const SUBSYSTEMS = [
  { name: "Web Static Edge (UI)", status: "Serving fallback", tone: "ok" as const },
  { name: "SENTINEL API", status: "Unreachable", tone: "crit" as const },
  { name: "OTel Collector Agents", status: "Buffering locally", tone: "ok" as const },
  { name: "VictoriaMetrics / ClickHouse", status: "Status unknown", tone: "warn" as const },
];

function clampTone(tone: "ok" | "warn" | "crit") {
  return toneVar(tone);
}

/** Split diagnostics + Subsystem Impact Matrix shown when the backend API is unreachable. */
export function ServiceUnavailablePage({ onRetry, endpoint = "/api/auth/me" }: ServiceUnavailablePageProps) {
  const [secs, setSecs] = useState(15);
  const [note, setNote] = useState<string | null>(null);
  const [theme, setTheme] = useState(() => getTheme());

  useEffect(() => {
    const id = window.setInterval(() => {
      setSecs((prev) => {
        if (prev <= 1) {
          onRetry();
          return 15;
        }
        return prev - 1;
      });
    }, 1000);
    return () => window.clearInterval(id);
  }, [onRetry]);

  function toggleTheme() {
    setTheme(switchTheme(theme));
  }

  function handleRetry() {
    setSecs(15);
    setNote(`Probed ${endpoint} at ${formatTime(new Date(), "time")} — waiting for 200 OK.`);
    onRetry();
  }

  function handleCopy() {
    const txt = `SENTINEL Unavailable | Time: ${new Date().toISOString()} | Endpoint: ${endpoint}`;
    navigator.clipboard?.writeText(txt).catch(() => {});
    setNote(`Copied: ${txt}`);
  }

  return (
    <div
      style={{
        minHeight: "100vh",
        backgroundColor: "var(--bg)",
        backgroundImage: "var(--bg-mesh)",
        color: "var(--text)",
        display: "flex",
        flexDirection: "column",
        padding: "20px 28px",
      }}
    >
      <header
        style={{
          maxWidth: 1080,
          width: "100%",
          margin: "0 auto 24px",
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
        }}
      >
        <strong style={{ letterSpacing: "0.08em" }}>SENTINEL</strong>
        <button
          type="button"
          onClick={toggleTheme}
          style={{
            background: "var(--panel)",
            border: "1px solid var(--glass-border)",
            color: "var(--text)",
            padding: "7px 14px",
            borderRadius: 999,
            fontSize: 12,
            fontWeight: 600,
            cursor: "pointer",
          }}
        >
          {theme === "dark" ? "Switch to Light theme" : "Switch to Dark theme"}
        </button>
      </header>

      <main
        style={{
          maxWidth: 1080,
          width: "100%",
          margin: "auto",
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))",
          gap: 24,
          alignItems: "start",
        }}
      >
        <section
          className="kpi-card"
          style={{
            borderTop: "4px solid var(--crit)",
            padding: 26,
            display: "flex",
            flexDirection: "column",
            gap: 16,
          }}
        >
          <span
            style={{
              alignSelf: "flex-start",
              padding: "4px 10px",
              borderRadius: 999,
              fontSize: 11,
              fontWeight: 700,
              border: "1px solid var(--crit)",
              color: "var(--crit)",
            }}
          >
            503 · SERVICE UNAVAILABLE
          </span>
          <h1 style={{ margin: 0, fontSize: 26 }}>Control plane is temporarily offline.</h1>
          <p style={{ margin: 0, fontSize: 14, lineHeight: 1.55, color: "var(--muted)" }}>
            The SENTINEL web console cannot reach the backend API. Host agents and OpenTelemetry collectors continue
            buffering metrics and logs locally so no telemetry is lost during recovery.
          </p>

          <div>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, color: "var(--muted)", marginBottom: 6 }}>
              <span>Auto-reconnecting to {endpoint}</span>
              <strong>{secs}s</strong>
            </div>
            <div className="well-inset" style={{ height: 6, borderRadius: 999, overflow: "hidden" }}>
              <div
                style={{
                  height: "100%",
                  width: `${(secs / 15) * 100}%`,
                  background: "var(--brand)",
                  transition: "width 1s linear",
                }}
              />
            </div>
          </div>

          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button
              type="button"
              onClick={handleRetry}
              style={{
                padding: "10px 16px",
                borderRadius: 9,
                border: "none",
                background: "var(--brand)",
                color: "var(--brand-ink)",
                fontWeight: 700,
                fontSize: 13,
                cursor: "pointer",
              }}
            >
              Retry connection
            </button>
            <button
              type="button"
              onClick={handleCopy}
              style={{
                padding: "10px 14px",
                borderRadius: 9,
                border: "1px solid var(--line)",
                background: "transparent",
                color: "var(--text)",
                fontWeight: 600,
                fontSize: 13,
                cursor: "pointer",
              }}
            >
              Copy diagnostic bundle
            </button>
          </div>
          {note && <div style={{ fontSize: 12, color: "var(--muted)" }}>{note}</div>}
        </section>

        <section className="kpi-card" style={{ padding: 26, display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ fontSize: 12, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.04em", color: "var(--muted)" }}>
            Subsystem Impact Matrix
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {SUBSYSTEMS.map((s) => (
              <div
                key={s.name}
                className="well-inset"
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  padding: "10px 12px",
                  fontSize: 13,
                }}
              >
                <span>{s.name}</span>
                <span style={{ fontSize: 11, fontWeight: 700, color: clampTone(s.tone) }}>{s.status}</span>
              </div>
            ))}
          </div>
          <div style={{ fontSize: 12, color: "var(--muted)", borderTop: "1px solid var(--line)", paddingTop: 10 }}>
            Need urgent status? Contact the platform on-call SRE or check your load-balancer VIP health.
          </div>
        </section>
      </main>
    </div>
  );
}
