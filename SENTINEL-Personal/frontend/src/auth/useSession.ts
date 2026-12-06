import { useCallback, useEffect, useState } from "react";
import { apiFetch, getEnv } from "../api/client";
import { apiKey, clearPersistedQueryCache, queryClient } from "../api/queryClient";

export interface User {
  username: string;
  display_name: string;
  role: "viewer" | "operator" | "manager" | "admin";
  environments: string[];
}

export type SessionStatus = "checking" | "signed-in" | "signed-out" | "unavailable";

export function useSession() {
  const [user, setUser] = useState<User | null>(null);
  const [status, setStatus] = useState<SessionStatus>("checking");

  const checkSession = useCallback(async () => {
    try {
      const resp = await apiFetch("/api/auth/me");
      if (resp.ok) {
        const data = await resp.json();
        queryClient.setQueryData(apiKey("/api/auth/me", getEnv()), data);
        setUser(data.user);
        setStatus("signed-in");
      } else if (resp.status >= 502) {
        setUser(null);
        setStatus("unavailable");
      } else {
        setUser(null);
        setStatus("signed-out");
      }
    } catch {
      setUser(null);
      setStatus("unavailable");
    }
  }, []);

  useEffect(() => {
    void checkSession();
    const onAuthRequired = () => {
      setUser(null);
      setStatus("signed-out");
    };
    window.addEventListener("sentinel:auth-required", onAuthRequired);
    return () => window.removeEventListener("sentinel:auth-required", onAuthRequired);
  }, [checkSession]);

  const signIn = useCallback(async (username: string, password: string): Promise<string | null> => {
    const resp = await apiFetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    if (resp.ok) {
      const data = await resp.json();
      queryClient.setQueryData(apiKey("/api/auth/me", getEnv()), data);
      setUser(data.user);
      setStatus("signed-in");
      return null;
    }
    const body = await resp.json().catch(() => ({}));
    return body.error ?? "Sign-in failed.";
  }, []);

  const signOut = useCallback(async () => {
    await apiFetch("/api/auth/logout", { method: "POST" });
    clearPersistedQueryCache();
    queryClient.clear();
    setUser(null);
    setStatus("signed-out");
  }, []);

  return { user, status, signIn, signOut, retry: checkSession };
}
