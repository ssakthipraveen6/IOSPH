import { Link } from "react-router-dom";

export type EntityKind = "app" | "component" | "host" | "database";

export function entityPath(kind: EntityKind, id: string): string {
  switch (kind) {
    case "app":
      return `/apps/${id}`;
    case "component": {
      const [app, comp] = id.split("/", 2);
      return `/apps/${app}/${comp ?? ""}`;
    }
    case "host":
      return `/hosts/${id}`;
    case "database":
      return `/databases/${id}`;
  }
}

export function EntityLink({ kind, id, label }: { kind: EntityKind; id: string; label?: string }) {
  return (
    <Link to={entityPath(kind, id)} style={{ color: "var(--brand)", fontWeight: 500 }}>
      {label ?? id}
    </Link>
  );
}
