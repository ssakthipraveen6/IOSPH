import { useState, type ReactNode } from "react";
import { getEnv } from "../api/client";
import { termHeadingProps } from "./glossary";

interface ViewFrameProps {
  title: string;
  actions?: ReactNode;
  loading?: boolean;
  error?: string | null;
  degraded?: boolean;
  degradedWhat?: string;
  children: ReactNode;
}

/** Standard page frame with title, optional header actions, Copy link button, thin loading bar and error/degraded banners. */
export function ViewFrame({
  title,
  actions,
  loading = false,
  error = null,
  degraded = false,
  degradedWhat = "data store",
  children,
}: ViewFrameProps) {
  const [copied, setCopied] = useState(false);

  function copyLink() {
    if (typeof window !== "undefined") {
      const u = new URL(window.location.href);
      const env = getEnv();
      if (env && !u.searchParams.has("env")) {
        u.searchParams.set("env", env);
      }
      if (navigator.clipboard?.writeText) {
        void navigator.clipboard.writeText(u.toString()).catch(() => {});
      }
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <h2 title={termHeadingProps(title).title} style={{ margin: 0, fontSize: 18, ...termHeadingProps(title).style }}>
          {title}
        </h2>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          {actions}
          <button
            type="button"
            onClick={copyLink}
            style={{
              padding: "4px 9px",
              fontSize: 11.5,
              borderRadius: 4,
              border: "1px solid var(--line)",
              background: "var(--panel)",
              color: copied ? "var(--brand)" : "var(--muted)",
              cursor: "pointer",
            }}
          >
            {copied ? "Copied!" : "Copy link"}
          </button>
        </div>
      </div>

      {loading && !error && (
        <div
          aria-hidden="true"
          style={{
            height: 2,
            width: "100%",
            background: "var(--brand)",
            borderRadius: 2,
            opacity: 0.75,
          }}
        />
      )}

      {error && (
        <div role="alert" style={{ color: "var(--crit)", fontSize: 13 }}>
          {error}
        </div>
      )}

      {degraded && (
        <div role="status" style={{ color: "var(--warn)", fontSize: 13 }}>
          The {degradedWhat} is not answering, so these results may be incomplete.
        </div>
      )}

      {children}
    </div>
  );
}
