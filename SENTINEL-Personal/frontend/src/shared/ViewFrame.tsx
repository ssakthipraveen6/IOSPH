import type { ReactNode } from "react";

interface ViewFrameProps {
  title: string;
  actions?: ReactNode;
  loading?: boolean;
  error?: string | null;
  degraded?: boolean;
  degradedWhat?: string;
  children: ReactNode;
}

/** Standard page frame with title, optional header actions, thin loading bar and error/degraded banners. */
export function ViewFrame({
  title,
  actions,
  loading = false,
  error = null,
  degraded = false,
  degradedWhat = "data store",
  children,
}: ViewFrameProps) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <h2 style={{ margin: 0, fontSize: 18 }}>{title}</h2>
        {actions && <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>{actions}</div>}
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
