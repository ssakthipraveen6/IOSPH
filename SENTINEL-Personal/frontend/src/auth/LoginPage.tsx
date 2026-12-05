import { FormEvent, useEffect, useState } from "react";
import { apiFetch } from "../api/client";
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

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "flex",
        flexDirection: "column",
        background: "var(--bg)",
      }}
    >
      <div style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center", padding: 24 }}>
      <form
        onSubmit={handleSubmit}
        style={{
          width: 340,
          background: "var(--panel)",
          border: "1px solid var(--line)",
          borderRadius: 8,
          padding: 24,
          display: "flex",
          flexDirection: "column",
          gap: 14,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <Logo height={32} />
          <div style={{ fontSize: 20, fontWeight: 700, color: "var(--brand)" }}>SENTINEL</div>
        </div>
        <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 13 }}>
          Username
          <input
            type="text"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            required
            autoFocus
            style={{ padding: "8px 10px", border: "1px solid var(--line)", borderRadius: 4, background: "var(--bg)", color: "var(--text)" }}
          />
        </label>
        <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 13 }}>
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            style={{ padding: "8px 10px", border: "1px solid var(--line)", borderRadius: 4, background: "var(--bg)", color: "var(--text)" }}
          />
        </label>
        {error && (
          <div role="alert" style={{ color: "var(--crit)", fontSize: 13 }}>
            {error}
          </div>
        )}
        <button
          type="submit"
          disabled={submitting}
          style={{
            padding: "9px 12px",
            borderRadius: 4,
            border: "none",
            background: "var(--brand)",
            color: "#ffffff",
            fontWeight: 600,
            cursor: "pointer",
          }}
        >
          Sign in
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
                padding: "9px 12px",
                borderRadius: 4,
                border: "1px solid var(--brand)",
                color: "var(--brand)",
                background: "transparent",
                fontWeight: 600,
                textAlign: "center",
                textDecoration: "none",
              }}
            >
              {methods.sso.label ?? "Sign in with SSO"}
            </a>
          </>
        )}
      </form>
      </div>
      <Footer />
    </div>
  );
}
