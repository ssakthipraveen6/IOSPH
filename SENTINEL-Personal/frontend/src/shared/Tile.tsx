import type { ReactNode } from "react";
import { EmptyState } from "./EmptyState";
import { termHeadingProps } from "./glossary";
import { Skeleton } from "./Skeleton";
import type { ApiState } from "./useApi";

const srOnlyStyle = {
  position: "absolute" as const,
  width: 1,
  height: 1,
  padding: 0,
  margin: -1,
  overflow: "hidden",
  clip: "rect(0, 0, 0, 0)",
  whiteSpace: "nowrap" as const,
  border: 0,
};

/** Self-contained dashboard tile: renders its header immediately and fills in when its query settles. */
export function Tile<T>({
  title,
  state,
  minHeight = 120,
  empty = "No data",
  isEmpty,
  actions,
  sources,
  children,
}: {
  title: string;
  state: ApiState<T>;
  minHeight?: number;
  empty?: string;
  isEmpty?: (data: T) => boolean;
  actions?: ReactNode;
  /** Data readiness source ids this tile needs (see /api/readiness); used to say why it is empty. */
  sources?: string[];
  children: (data: T) => ReactNode;
}) {
  let body: ReactNode;
  if (state.loading) {
    body = (
      <div>
        <span role="status" style={srOnlyStyle}>
          Loading
        </span>
        <Skeleton width="100%" height={minHeight} radius={6} />
      </div>
    );
  } else if (state.error && !state.data) {
    body = (
      <div
        role="alert"
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
          color: "var(--crit)",
          fontSize: 13,
        }}
      >
        <span>{state.error}</span>
        <button
          type="button"
          onClick={state.reload}
          style={{
            background: "transparent",
            border: "1px solid var(--crit)",
            color: "var(--crit)",
            borderRadius: 4,
            padding: "4px 10px",
            cursor: "pointer",
            fontSize: 12,
          }}
        >
          Retry
        </button>
      </div>
    );
  } else if (state.data && (!isEmpty || !isEmpty(state.data))) {
    body = children(state.data);
  } else {
    body = (
      <EmptyState
        message={state.degraded ? "Metrics store not reachable right now" : empty}
        sources={state.degraded ? undefined : sources}
      />
    );
  }

  return (
    <section
      style={{
        background: "var(--panel)",
        border: "1px solid var(--line)",
        borderRadius: 8,
        padding: 12,
        minHeight,
        display: "flex",
        flexDirection: "column",
        gap: 10,
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <h3 title={termHeadingProps(title).title} style={{ margin: 0, fontSize: 14, ...termHeadingProps(title).style }}>
          {title}
        </h3>
        {actions && <div style={{ display: "flex", gap: 6, alignItems: "center" }}>{actions}</div>}
      </div>
      <div style={{ flex: 1 }}>{body}</div>
    </section>
  );
}
