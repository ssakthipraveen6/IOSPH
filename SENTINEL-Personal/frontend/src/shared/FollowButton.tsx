import { useState } from "react";
import { apiFetch } from "../api/client";
import { readApiError, useApi } from "./useApi";

interface SubscriptionPayload {
  email: string | null;
  apps: string[];
  digest_at_utc: string;
}

/**
 * Follow / Unfollow an app. Followers get one daily digest email (open problems, alerts,
 * what changed and planned changes) for every app they follow.
 */
export function FollowButton({ app }: { app: string }) {
  const { data, reload } = useApi<SubscriptionPayload>("/api/subscriptions");
  const [asking, setAsking] = useState(false);
  const [email, setEmail] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const apps = data?.apps ?? [];
  const following = apps.includes(app);

  async function save(nextApps: string[], nextEmail: string | null) {
    setBusy(true);
    setMsg(null);
    const r = await apiFetch("/api/subscriptions", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: nextEmail, apps: nextApps }),
    });
    setBusy(false);
    if (!r.ok) {
      setMsg({ ok: false, text: await readApiError(r) });
      return;
    }
    setAsking(false);
    setMsg({
      ok: true,
      text: nextApps.includes(app)
        ? `Following. Daily digest at ${data?.digest_at_utc ?? "03:00"} UTC.`
        : "Unfollowed.",
    });
    reload();
  }

  function onClick() {
    if (following) {
      void save(apps.filter((a) => a !== app), data?.email ?? null);
    } else if (data?.email) {
      void save([...apps, app], data.email);
    } else {
      setAsking(true);
    }
  }

  return (
    <span data-testid="follow" style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
      <button
        type="button"
        disabled={busy || !data}
        onClick={onClick}
        title="Get a daily digest email for this app"
        style={{
          padding: "4px 10px",
          fontSize: 12,
          borderRadius: 4,
          border: "1px solid var(--brand)",
          background: following ? "color-mix(in srgb, var(--brand) 12%, transparent)" : "transparent",
          color: "var(--brand)",
          fontWeight: 600,
          cursor: busy ? "wait" : "pointer",
        }}
      >
        {following ? "Following ✓" : "Follow"}
      </button>
      {asking && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void save([...apps, app], email.trim());
          }}
          style={{ display: "inline-flex", gap: 6 }}
        >
          <input
            type="email"
            required
            aria-label="Digest email"
            placeholder="team mailbox for the digest"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            style={{ fontSize: 12, padding: "3px 6px", width: 220 }}
          />
          <button type="submit" disabled={busy} style={{ fontSize: 12 }}>
            Save
          </button>
        </form>
      )}
      {msg && (
        <span role={msg.ok ? "status" : "alert"} style={{ fontSize: 12, color: msg.ok ? "var(--ok)" : "var(--crit)" }}>
          {msg.text}
        </span>
      )}
    </span>
  );
}
