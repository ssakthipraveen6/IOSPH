export interface AiUsageMetrics {
  requests?: number | null;
  latencyP95Ms?: number | null;
  tokensIn?: number | null;
  tokensOut?: number | null;
  rateLimited429?: number | null;
  failedToolCalls?: number | null;
  deniedToolCalls?: number | null;
  pricePer1kTokens?: number | null;
}

export function AiUsagePanel({ metrics }: { metrics: AiUsageMetrics }) {
  const totalTokens = (metrics.tokensIn ?? 0) + (metrics.tokensOut ?? 0);
  const cost =
    metrics.pricePer1kTokens != null && totalTokens > 0
      ? `$${((totalTokens / 1000) * metrics.pricePer1kTokens).toFixed(2)}`
      : "price not set";

  const items = [
    { label: "Requests", value: metrics.requests != null ? String(metrics.requests) : "No data" },
    { label: "Latency p95", value: metrics.latencyP95Ms != null ? `${metrics.latencyP95Ms} ms` : "No data" },
    { label: "Tokens (in/out)", value: totalTokens > 0 ? `${metrics.tokensIn ?? 0} / ${metrics.tokensOut ?? 0}` : "No data" },
    { label: "Estimated cost", value: cost },
    { label: "429 Rate limits", value: metrics.rateLimited429 != null ? String(metrics.rateLimited429) : "No data" },
    { label: "Failed tool calls", value: metrics.failedToolCalls != null ? String(metrics.failedToolCalls) : "No data" },
    { label: "Denied tool calls", value: metrics.deniedToolCalls != null ? String(metrics.deniedToolCalls) : "No data" },
  ];

  return (
    <section
      aria-label="AI usage"
      style={{
        border: "1px solid var(--line)",
        borderRadius: 8,
        padding: 12,
        background: "var(--panel)",
        display: "flex",
        flexDirection: "column",
        gap: 10,
      }}
    >
      <h3 style={{ margin: 0, fontSize: 14 }}>AI usage</h3>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 8 }}>
        {items.map((it) => (
          <div key={it.label} style={{ border: "1px solid var(--line)", borderRadius: 6, padding: "8px 10px" }}>
            <div style={{ fontSize: 11, color: "var(--muted)" }}>{it.label}</div>
            <div style={{ fontSize: 14, fontWeight: 700, marginTop: 2 }}>{it.value}</div>
          </div>
        ))}
      </div>
    </section>
  );
}
