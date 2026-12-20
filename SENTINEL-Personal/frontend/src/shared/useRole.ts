import { useApi } from "./useApi";

export type Role = "viewer" | "operator" | "manager" | "admin";
const RANK: Record<Role, number> = { viewer: 1, operator: 2, manager: 3, admin: 4 };

/**
 * The signed-in user's role, read from the cached /api/auth/me reply.
 * `atLeast(r)` is true when the role is known and ranks at or above `r`, and also while the
 * role is not known yet: buttons are only hidden when the role is known to be too low.
 * The server checks every write again, so this is about not showing buttons that would fail.
 */
export function useRole() {
  const me = useApi<{ user?: { username?: string; role?: string } }>("/api/auth/me");
  const raw = me.data?.user?.role;
  const role: Role | null = raw && raw in RANK ? (raw as Role) : null;
  const atLeast = (r: Role) => role === null || RANK[role] >= RANK[r];
  return { role, username: me.data?.user?.username ?? null, atLeast };
}
