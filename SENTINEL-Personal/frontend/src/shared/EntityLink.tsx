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

/** Map a dependency-map node id (from depmap.py) to a UI route, or null if non-navigable. */
export function nodePath(id: string): string | null {
  if (!id || id.startsWith("ip:")) return null;
  if (id.startsWith("app:")) {
    const app = id.slice(4);
    return app ? `/apps/${encodeURIComponent(app)}` : null;
  }
  if (id.startsWith("group:")) {
    const rest = id.slice(6);
    const [app] = rest.split("/", 2);
    return app ? `/hosts?app=${encodeURIComponent(app)}&group=pool` : null;
  }
  if (id.startsWith("host:")) {
    const host = id.slice(5);
    return host ? `/hosts/${encodeURIComponent(host)}` : null;
  }
  if (id.startsWith("avi:")) {
    const vs = id.slice(4);
    return vs ? `/network-edge?vs=${encodeURIComponent(vs)}` : null;
  }
  if (id.startsWith("nas:")) {
    const exp = id.slice(4);
    return exp ? `/storage?export=${encodeURIComponent(exp)}` : null;
  }
  if (id.startsWith("shared/")) {
    return `/dependencies?node=${encodeURIComponent(id)}`;
  }
  if (id.startsWith("k8s:")) {
    const rest = id.slice(4);
    const [cluster, ns] = rest.split("/", 2);
    if (cluster && ns) return `/kubernetes/${encodeURIComponent(cluster)}/${encodeURIComponent(ns)}`;
    return cluster ? `/kubernetes/${encodeURIComponent(cluster)}` : null;
  }
  if (!id.includes(":") && id.includes("/")) {
    const [app, comp] = id.split("/", 2);
    return app && comp ? `/apps/${encodeURIComponent(app)}/${encodeURIComponent(comp)}` : null;
  }
  return null;
}

export function EntityLink({ kind, id, label }: { kind: EntityKind; id: string; label?: string }) {
  return (
    <Link to={entityPath(kind, id)} style={{ color: "var(--brand)", fontWeight: 500 }}>
      {label ?? id}
    </Link>
  );
}
