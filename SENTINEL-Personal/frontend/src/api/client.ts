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
  let saved: string | null = null;
  try {
    saved = window.localStorage.getItem(ENV_KEY);
  } catch {
    saved = null;
  }
  const env = saved && allowed.includes(saved) ? saved : allowed[0] ?? "staging";
  currentEnv = env;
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
    const parts = path.split("/").filter(Boolean);
    const area = parts.length >= 2 ? `/${parts[0]}/${parts[1]}` : "/api";
    const env = currentEnv;
    void import("./queryClient").then(({ queryClient }) => {
      void queryClient.invalidateQueries({
        predicate: (q) =>
          Array.isArray(q.queryKey) &&
          q.queryKey[0] === "api" &&
          q.queryKey[1] === env &&
          typeof q.queryKey[2] === "string" &&
          q.queryKey[2].startsWith(area),
      });
    });
  }

  return resp;
}
