function readCookie(name: string): string | undefined {
  const match = document.cookie
    .split(";")
    .map((c) => c.trim())
    .find((c) => c.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : undefined;
}

// The environment chosen with the PROD/STG toggle. Every API call sends it, and the
// backend returns only that environment's apps, components, alerts, logs and metrics.
const ENV_KEY = "sentinel.env";
let currentEnv: string | null = null;

export function getEnv(): string | null {
  return currentEnv;
}

export function setEnv(env: string): void {
  currentEnv = env;
  try {
    window.localStorage.setItem(ENV_KEY, env);
  } catch {
    // storage blocked: the choice lasts until the page reloads
  }
}

/** The environment to start with: the last one chosen, if this user may still see it. */
export function initialEnv(allowed: string[]): string {
  let urlEnv: string | null = null;
  try {
    urlEnv = new URLSearchParams(window.location.search).get("env");
  } catch {
    urlEnv = null;
  }
  let saved: string | null = null;
  try {
    saved = window.localStorage.getItem(ENV_KEY);
  } catch {
    saved = null;
  }
  const env =
    urlEnv && allowed.includes(urlEnv)
      ? urlEnv
      : saved && allowed.includes(saved)
        ? saved
        : allowed[0] ?? "staging";
  setEnv(env);
  return env;
}

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (currentEnv && !headers.has("X-Sentinel-Env")) {
    headers.set("X-Sentinel-Env", currentEnv);
  }

  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const csrf = readCookie("sentinel_csrf");
    if (csrf && !headers.has("X-CSRF-Token")) {
      headers.set("X-CSRF-Token", csrf);
    }
  }

  const resp = await fetch(path, {
    ...init,
    headers,
    credentials: init.credentials ?? "same-origin",
  });

  if (resp.status === 401 && !path.startsWith("/api/auth/")) {
    window.dispatchEvent(new CustomEvent("sentinel:auth-required"));
  }

  if (resp.ok && !["GET", "HEAD", "OPTIONS"].includes(method) && path.startsWith("/api/")) {
    const areas = prefixesAfterWrite(path);
    const env = currentEnv;
    void import("./queryClient").then(({ queryClient }) => {
      void queryClient.invalidateQueries({
        predicate: (q) =>
          Array.isArray(q.queryKey) &&
          q.queryKey[0] === "api" &&
          q.queryKey[1] === env &&
          typeof q.queryKey[2] === "string" &&
          areas.some((a) => (q.queryKey[2] as string).startsWith(a)),
      });
    });
  }

  return resp;
}

// Final plan F1 (Q11): pages that a write makes out of date, besides the write's own area.
// Same list as the server's view cache (backend api/cache.py WRITE_INVALIDATES).
const WRITE_INVALIDATES: Array<[string, string[]]> = [
  ["/api/inbox/", ["/api/inbox", "/api/alerts", "/api/estate", "/api/apps"]],
  ["/api/problems/", ["/api/problems", "/api/correlation", "/api/estate"]],
  ["/api/approvals/", ["/api/approvals", "/api/actions"]],
  ["/api/actions/", ["/api/approvals", "/api/actions"]],
  ["/api/maintenance", ["/api/maintenance", "/api/changes", "/api/estate", "/api/apps", "/api/health"]],
  ["/api/subscriptions", ["/api/subscriptions"]],
  ["/api/renewals/", ["/api/renewals", "/api/licences", "/api/risks"]],
];

/** Query-key prefixes to refresh after a successful write to `path`. */
export function prefixesAfterWrite(path: string): string[] {
  const clean = path.split("?")[0];
  const parts = clean.split("/").filter(Boolean);
  const out = [parts.length >= 2 ? `/${parts[0]}/${parts[1]}` : "/api"];
  for (const [start, prefixes] of WRITE_INVALIDATES) {
    if (clean === start.replace(/\/$/, "") || clean.startsWith(start)) {
      for (const p of prefixes) if (!out.includes(p)) out.push(p);
    }
  }
  return out;
}
