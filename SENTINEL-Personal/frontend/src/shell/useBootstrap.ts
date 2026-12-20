import { useEffect } from "react";
import { queryClient } from "../api/queryClient";
import type { User } from "../auth/useSession";
import { useApi } from "../shared/useApi";

export interface ViewOffDetail {
  by?: string | null;
  at?: string | null;
  reason?: string | null;
}

export interface ActiveMaintenanceItem {
  id: string;
  reason: string;
  scope?: Record<string, string>;
  end?: string | null;
}

export interface BootstrapData {
  user: User;
  environments: string[];
  ui_max_phase: number;
  views_off: string[];
  views_off_detail: Record<string, ViewOffDetail>;
  active_maintenance?: ActiveMaintenanceItem[];
  maintenance_notice?: string | null;
  /** SENTINEL_UI_TIME_ZONE, e.g. "Asia/Kolkata". */
  time_zone?: string;
  /** Agents online tile turns amber / red below these percentages. */
  agents_warn_pct?: number;
  agents_crit_pct?: number;
}

export function useBootstrap(enabled = true) {
  useEffect(() => {
    const onSwitches = () => {
      void queryClient.invalidateQueries({
        predicate: (q) => Array.isArray(q.queryKey) && q.queryKey[2] === "/api/bootstrap",
      });
    };
    window.addEventListener("sentinel:switches-updated", onSwitches);
    return () => window.removeEventListener("sentinel:switches-updated", onSwitches);
  }, []);

  return useApi<BootstrapData>(enabled ? "/api/bootstrap" : null, { staleTime: 60_000 });
}
