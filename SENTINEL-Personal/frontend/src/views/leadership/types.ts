export interface SharedItemRow extends Record<string, unknown> {
  id: string;
  name: string;
  kind: string;
  owner_group: string;
  snow_ci: string;
  enabled: boolean;
  off_reason: string | null;
  level: string;
  how: string;
  watched: boolean;
  status: string;
  status_source: string;
  status_reason: string;
  apps_using: string[];
  incidents: number;
  p1: number;
  p2: number;
  minutes: number;
  tools: string[];
  last_at: string | null;
}

export interface SharedIncidentRow extends Record<string, unknown> {
  shared_id: string;
  shared_name: string;
  started_at: string;
  ended_at: string | null;
  minutes: number;
  priority: string | null;
  our_inc: string | null;
  owner_inc: string | null;
  problem_id: string | null;
  tools: string[];
  what: string;
  status: "open" | "resolved";
  found_by: string[];
}

export interface SharedTotals {
  items: number;
  watched: number;
  hurting_now: number;
  incidents: number;
  p1: number;
  p2: number;
  minutes: number;
  apps_hit: string[];
}

export interface SharedInfraResponse {
  days: number;
  generated_at: string;
  match_window_minutes: number;
  sources: Record<string, string>;
  totals: SharedTotals;
  items: SharedItemRow[];
  incidents: SharedIncidentRow[];
}

export interface DrRow extends Record<string, unknown> {
  app: string;
  date: string | null;
  kind: string | null;
  passed: boolean | null;
  age_days: number | null;
  rto_target_min: number | null;
  rto_actual_min: number | null;
  rpo_target_min: number | null;
  rpo_actual_min: number | null;
  ok: boolean;
  reason: string;
  notes: string;
}

export interface RiskRow {
  kind: string;
  severity: string;
  item: string;
  title: string;
  detail: string;
  due_at: string | null;
  apps: string[];
  owner: string;
}

export interface LeadershipResponse {
  days: number;
  generated_at: string;
  apps: string[];
  sources: Record<string, string>;
  availability: {
    state: string;
    reason: string | null;
    met: number;
    total: number;
    below: string[];
    apps: { app: string; objective: number; sli: number | null; budget_left_pct: number | null; state: string }[];
  };
  incidents: { p1: number | null; p2: number | null; prev_p1: number | null; prev_p2: number | null; state: string; reason: string | null };
  response: {
    mtta_minutes: number | null;
    mttr_minutes: number | null;
    mttr_source: string | null;
    mttd_minutes: number | null;
    mttd_reason: string;
  };
  causes: {
    ours: { problems: number; minutes: number };
    shared: { problems: number; minutes: number };
    change: { problems: number; minutes: number };
    shared_pct: number | null;
  };
  changes: { total: number; caused_problem: number; failure_pct: number | null; state: string; reason: string | null };
  dr: { state: string; reason: string | null; file: string | null; ok: number; total: number; apps: DrRow[] };
  security: {
    sla_days: { critical: number; high: number };
    critical_open: number;
    high_open: number;
    critical_past_sla: number;
    high_past_sla: number;
    state: string;
    reason: string | null;
  };
  expiring: { kind: string; name: string; app: string; days_left: number }[];
  expiring_count: number;
  risks: RiskRow[];
  shared_infra: SharedTotals;
  alert_quality?: {
    total_alerts: number;
    noise_alerts: number;
    precision_pct: number | null;
    duplicate_pct: number | null;
  };
}
