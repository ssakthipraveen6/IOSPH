export interface ServiceStat {
  name: string;
  app: string | null;
  calls: number;
  errors: number;
  error_pct: number;
  p95_ms: number | null;
  rate_per_min: number;
}

export interface Edge {
  client: string;
  server: string;
  calls: number;
  errors: number;
}

export interface ServicesResponse {
  window_min: number;
  services: ServiceStat[];
  edges: Edge[];
}

export interface OperationStat {
  name: string;
  calls: number;
  errors: number;
  p95_ms: number | null;
}

export interface ServiceDetail {
  service: ServiceStat;
  operations: OperationStat[];
  callers: Edge[];
  callees: Edge[];
}

export interface TraceSummary {
  trace_id: string;
  service: string;
  operation: string;
  started_at: string;
  duration_ms: number;
  error: boolean;
  app: string | null;
}

export interface SpanRow {
  span_id: string;
  parent_id: string;
  service: string;
  name: string;
  kind: string;
  started_at: string;
  duration_ms: number;
  offset_ms: number;
  error: boolean;
  status_message: string;
  attributes: Record<string, string>;
}

export interface TraceDetail {
  trace_id: string;
  started_at: string;
  duration_ms: number;
  services: string[];
  error: boolean;
  spans: SpanRow[];
}

export const TRACE_SOURCES = ["traces"];

export function ms(v: number | null): string {
  if (v === null) return "—";
  return v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v)} ms`;
}
