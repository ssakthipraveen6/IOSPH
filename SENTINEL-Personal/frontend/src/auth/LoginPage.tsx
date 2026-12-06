import { FormEvent, useEffect, useState } from "react";
import { apiFetch, setEnv } from "../api/client";
import { getTheme, toggleTheme as switchTheme } from "../shared/theme";
import { Footer } from "../shell/Footer";
import { Logo } from "../shell/Logo";
import type { User } from "./useSession";

interface LoginPageProps {
  onSignedIn: (user: User) => void;
  signInFn?: (username: string, password: string) => Promise<string | null>;
}

interface SignInMethods {
  password: boolean;
  sso: { enabled: boolean; label: string | null };
}

type SignalLayerKey = "apps" | "infra" | "correlate";

const SIGNAL_LAYERS: Record<SignalLayerKey, { title: string; sub: string; desc: string; status: string; tone: "ok" | "warn" }> = {
  apps: {
    title: "Applications",
    sub: "SLOs · Journeys · Traces",
    desc: "Tracks golden journeys, p95 latency deltas, and per-product scorecards.",
    status: "Ready",
    tone: "ok",
  },
  infra: {
    title: "Infrastructure",
    sub: "Hosts · DBs · K8s · NAS",
    desc: "Monitors Linux/Windows fleets, databases, Kubernetes clusters, Avi VIPs, and NAS.",
    status: "Telemetry live",
    tone: "ok",
  },
  correlate: {
    title: "Correlation",
    sub: "Changes · Blast radius",
    desc: "Links open problems to recent ITSM/host changes and computes blast radius.",
    status: "Root-cause active",
    tone: "warn",
  },
};

/** The error the SSO callback put in ?sso_error=, removed from the address bar once read. */
function takeSsoError(): string | null {
  const params = new URLSearchParams(window.location.search);
  const msg = params.get("sso_error");
  if (msg) {
    params.delete("sso_error");
    const rest = params.toString();
    window.history.replaceState(null, "", window.location.pathname + (rest ? `?${rest}` : "") + window.location.hash);
  }
  return msg;
}

function ssoStartUrl(): string {
  const next = window.location.pathname + window.location.search + window.location.hash;
  return `/api/auth/sso/start?next=${encodeURIComponent(next || "/")}`;
}

export function LoginPage({ onSignedIn, signInFn }: LoginPageProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [capsLock, setCapsLock] = useState(false);
  const [selectedLayer, setSelectedLayer] = useState<SignalLayerKey>("apps");
  const [targetEnv, setTargetEnv] = useState<"prod" | "staging" | "stg_demo">("prod");
  const [theme, setTheme] = useState(() => getTheme());
  const [error, setError] = useState<string | null>(() => takeSsoError());
  const [submitting, setSubmitting] = useState(false);
  const [methods, setMethods] = useState<SignInMethods | null>(null);

  useEffect(() => {
    let alive = true;
    apiFetch("/api/auth/methods")
      .then((r) => (r.ok ? r.json() : null))
      .then((m) => {
        if (alive && m) setMethods(m as SignInMethods);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  function toggleTheme() {
    setTheme(switchTheme(theme));
  }

  function handleEnvSelect(env: "prod" | "staging" | "stg_demo") {
    setTargetEnv(env);
    setEnv(env);
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      if (signInFn) {
        const err = await signInFn(username, password);
        if (err) {
          setError(err);
        }
        return;
      }
      const resp = await apiFetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      const body = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        setError(body.error ?? "Sign-in failed.");
        return;
      }
      onSignedIn(body.user);
    } catch {
      setError("Sign-in service unavailable.");
    } finally {
      setSubmitting(false);
    }
  }

  const trimmedUser = username.trim();
  const normalizedUser = trimmedUser.replace(/^.*\\/, "").replace(/@.*$/, "");
  const activeLayer = SIGNAL_LAYERS[selectedLayer];

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "flex",
        flexDirection: "column",
        backgroundColor: "var(--bg)",
        backgroundImage: "var(--bg-mesh)",
        color: "var(--text)",
      }}
    >
      <header
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          padding: "16px 28px",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <Logo height={30} />
          <span style={{ fontSize: 16, fontWeight: 800, letterSpacing: "0.08em", color: "var(--brand)" }}>
            SENTINEL
          </span>
        </div>
        <button
          type="button"
          onClick={toggleTheme}
          style={{
            background: "var(--panel)",
            border: "1px solid var(--glass-border)",
            color: "var(--text)",
            padding: "7px 14px",
            borderRadius: 999,
            cursor: "pointer",
            fontSize: 12,
            fontWeight: 600,
          }}
        >
          {theme === "dark" ? "Switch to Light theme" : "Switch to Dark theme"}
        </button>
      </header>

      <main
        style={{
          flex: 1,
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))",
          gap: 32,
          maxWidth: 1080,
          width: "100%",
          margin: "0 auto",
          padding: "16px 28px 36px",
          alignItems: "center",
        }}
      >
        <section style={{ display: "flex", flexDirection: "column", gap: 18 }}>
          <h1 style={{ margin: 0, fontSize: "clamp(26px, 3.4vw, 38px)", lineHeight: 1.15, letterSpacing: "-0.02em" }}>
            Unified observability &amp; root-cause correlation.
          </h1>
          <p style={{ margin: 0, color: "var(--muted)", fontSize: 15, lineHeight: 1.55, maxWidth: 520 }}>
            Sign in with your Active Directory credentials or Corporate SSO to inspect live application health,
            infrastructure telemetry, golden journeys, and blast-radius dependencies.
          </p>

          <div className="kpi-card" style={{ padding: 16, display: "flex", flexDirection: "column", gap: 12 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, fontWeight: 700, color: "var(--muted)" }}>
              <span>INTERACTIVE SIGNAL PREVIEW</span>
              <span>Target: {targetEnv === "stg_demo" ? "DEMO" : targetEnv.toUpperCase()}</span>
            </div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 10 }}>
              {(Object.keys(SIGNAL_LAYERS) as SignalLayerKey[]).map((key) => {
                const layer = SIGNAL_LAYERS[key];
                const active = selectedLayer === key;
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setSelectedLayer(key)}
                    className="well-inset"
                    style={{
                      textAlign: "left",
                      padding: "10px 12px",
                      borderRadius: 10,
                      border: `1px solid ${active ? "var(--brand)" : "var(--line)"}`,
                      cursor: "pointer",
                      color: "var(--text)",
                    }}
                  >
                    <div style={{ fontSize: 12, fontWeight: 700 }}>{layer.title}</div>
                    <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 3 }}>{layer.sub}</div>
                  </button>
                );
              })}
            </div>
            <div
              style={{
                paddingTop: 10,
                borderTop: "1px solid var(--line)",
                display: "flex",
                justifyContent: "space-between",
                gap: 8,
                fontSize: 12,
                color: "var(--muted)",
              }}
            >
              <span>{activeLayer.desc}</span>
              <span style={{ fontWeight: 700, color: activeLayer.tone === "ok" ? "var(--ok)" : "var(--warn)", whiteSpace: "nowrap" }}>
                {activeLayer.status}
              </span>
            </div>
          </div>
        </section>

        <form
          onSubmit={handleSubmit}
          className="kpi-card"
          style={{
            borderTop: "3px solid var(--brand)",
            padding: 26,
            display: "flex",
            flexDirection: "column",
            gap: 14,
            maxWidth: 430,
            width: "100%",
            justifySelf: "center",
          }}
        >
          <div>
            <div style={{ fontSize: 20, fontWeight: 800 }}>Sign in to SENTINEL</div>
            <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 2 }}>
              Choose target workspace and authenticate
            </div>
          </div>

          <div
            role="group"
            aria-label="Target workspace"
            className="well-inset"
            style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 6, padding: 4 }}
          >
            {(
              [
                { id: "prod", label: "PROD" },
                { id: "staging", label: "STG" },
                { id: "stg_demo", label: "DEMO" },
              ] as const
            ).map((env) => {
              const active = targetEnv === env.id;
              return (
                <button
                  key={env.id}
                  type="button"
                  onClick={() => handleEnvSelect(env.id)}
                  style={{
                    border: "none",
                    borderRadius: 7,
                    padding: "6px 8px",
                    fontSize: 12,
                    fontWeight: 700,
                    cursor: "pointer",
                    background: active ? "var(--brand)" : "transparent",
                    color: active ? "var(--brand-ink)" : "var(--muted)",
                  }}
                >
                  {env.label}
                </button>
              );
            })}
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, fontWeight: 600, color: "var(--muted)" }}>
              <label htmlFor="sentinel-login-user">Username</label>
              {trimmedUser && normalizedUser !== trimmedUser && (
                <span style={{ fontWeight: 400 }}>→ {normalizedUser}</span>
              )}
            </div>
            <input
              id="sentinel-login-user"
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              required
              autoFocus
              placeholder="e.g. jdoe"
              style={{
                padding: "10px 12px",
                border: "1px solid var(--line)",
                borderRadius: 9,
                background: "var(--panel-solid)",
                color: "var(--text)",
                fontSize: 14,
              }}
            />
          </div>

          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, fontWeight: 600, color: "var(--muted)" }}>
              <label htmlFor="sentinel-login-pass">Password</label>
              {capsLock && <span style={{ color: "var(--warn)" }}>Caps Lock is ON</span>}
            </div>
            <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
              <input
                id="sentinel-login-pass"
                type={showPw ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                onKeyUp={(e) => setCapsLock(Boolean(e.getModifierState?.("CapsLock")))}
                required
                style={{
                  width: "100%",
                  padding: "10px 52px 10px 12px",
                  border: "1px solid var(--line)",
                  borderRadius: 9,
                  background: "var(--panel-solid)",
                  color: "var(--text)",
                  fontSize: 14,
                }}
              />
              <button
                type="button"
                onClick={() => setShowPw((v) => !v)}
                style={{
                  position: "absolute",
                  right: 10,
                  background: "none",
                  border: "none",
                  color: "var(--muted)",
                  fontSize: 11,
                  fontWeight: 700,
                  cursor: "pointer",
                }}
              >
                {showPw ? "HIDE" : "SHOW"}
              </button>
            </div>
          </div>

          {error && (
            <div role="alert" style={{ color: "var(--crit)", fontSize: 13, fontWeight: 600 }}>
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            style={{
              padding: "11px 14px",
              borderRadius: 9,
              border: "none",
              background: "var(--brand)",
              color: "var(--brand-ink)",
              fontWeight: 700,
              fontSize: 14,
              cursor: submitting ? "wait" : "pointer",
            }}
          >
            {submitting ? "Authenticating…" : "Sign in"}
          </button>

          {methods?.sso.enabled && (
            <>
              <div style={{ display: "flex", alignItems: "center", gap: 8, color: "var(--muted)", fontSize: 12 }}>
                <span style={{ flex: 1, height: 1, background: "var(--line)" }} />
                or
                <span style={{ flex: 1, height: 1, background: "var(--line)" }} />
              </div>
              <a
                href={ssoStartUrl()}
                style={{
                  padding: "10px 12px",
                  borderRadius: 9,
                  border: "1px solid var(--brand)",
                  color: "var(--brand)",
                  background: "transparent",
                  fontWeight: 600,
                  fontSize: 13,
                  textAlign: "center",
                  textDecoration: "none",
                }}
              >
                {methods.sso.label ?? "Sign in with SSO"}
              </a>
            </>
          )}
        </form>
      </main>
      <Footer />
    </div>
  );
}
