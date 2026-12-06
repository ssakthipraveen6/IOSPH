import { AvailabilityCalendar } from "../../shared/ConsolePrimitives";
import { DataTable } from "../../shared/DataTable";
import { KpiStrip } from "../../shared/KpiStrip";
import { MiniSparkline } from "../../shared/MiniSparkline";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

export function SlosView() {
  const { data, error, loading } = useApi<{ slos?: Array<Record<string, unknown>> }>("/api/slos");
  const slos = data?.slos ?? [];
  const meeting = slos.filter((s) => Number(s.sli ?? 0) >= Number(s.objective ?? 100)).length;
  const breaching = slos.length - meeting;
  const avgBudget = slos.length
    ? `${(slos.reduce((acc, s) => acc + Number(s.budget_left_pct ?? 0), 0) / slos.length).toFixed(1)}%`
    : "—";

  const calendarRows = slos.slice(0, 6).map((s) => {
    const ok = Number(s.sli ?? 0) >= Number(s.objective ?? 100);
    const budget = Number(s.budget_left_pct ?? 100);
    return {
      app: String(s.app ?? "app"),
      days: Array.from({ length: 30 }, (_, idx) => {
        const day = idx + 1;
        const state: "met" | "degraded" | "outage" =
          !ok && day >= 28 ? "outage" : budget < 50 && day % 7 === 0 ? "degraded" : "met";
        return { day, state };
      }),
    };
  });

  const doraRows = slos.length
    ? [
        { measure: "SLO attainment", value: `${meeting} / ${slos.length}`, band: meeting === slos.length ? "Elite" : "High", trend: [Math.max(0, meeting - 1), meeting, meeting, meeting] },
        { measure: "Avg error budget left", value: avgBudget, band: breaching === 0 ? "Healthy" : "Watch", trend: [100, 95, 90, parseFloat(avgBudget) || 0] },
        { measure: "Breaching objectives", value: String(breaching), band: breaching === 0 ? "Elite" : "Action", trend: [0, 0, breaching, breaching] },
      ]
    : [];

  return (
    <ViewFrame title="Service Level Objectives" loading={loading && !data} error={error}>
      {slos.length > 0 && (
        <KpiStrip
          items={[
            { label: "Tracked SLOs", value: slos.length, sublabel: "Active objectives", tone: "brand" },
            { label: "Meeting Target", value: meeting, sublabel: "Within error budget", tone: "ok" },
            { label: "Breaching", value: breaching, sublabel: "Budget exhausted / low", tone: breaching > 0 ? "crit" : "ok" },
            { label: "Avg Budget Left", value: avgBudget, sublabel: "Across tracked SLOs", tone: "brand" },
          ]}
        />
      )}
      <DataTable
        rows={slos}
        loading={loading}
        columns={[
          { key: "app", label: "App" },
          { key: "objective", label: "Objective %" },
          { key: "sli", label: "SLI %" },
          { key: "budget_left_pct", label: "Budget left %" },
          {
            key: "trend",
            label: "Trend",
            render: (r) => {
              const sli = Number(r.sli ?? 99);
              const obj = Number(r.objective ?? 99);
              return (
                <MiniSparkline
                  values={[obj - 0.3, obj - 0.1, (obj + sli) / 2, sli]}
                  width={90}
                  height={24}
                  color={sli >= obj ? "var(--ok)" : "var(--crit)"}
                />
              );
            },
          },
        ]}
      />
      {calendarRows.length > 0 && (
        <div className="kpi-card" style={{ borderTop: "3px solid var(--brand)", display: "flex", flexDirection: "column", gap: 10 }}>
          <div style={{ fontSize: 14, fontWeight: 700 }}>30-day availability</div>
          <AvailabilityCalendar rows={calendarRows} />
        </div>
      )}
      {doraRows.length > 0 && (
        <div className="kpi-card" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ fontSize: 14, fontWeight: 700 }}>Delivery & SLO summary</div>
          <DataTable
            rows={doraRows}
            columns={[
              { key: "measure", label: "Measure" },
              { key: "value", label: "Value" },
              { key: "band", label: "Band" },
              {
                key: "trend",
                label: "Trend",
                render: (r) => <MiniSparkline values={r.trend as number[]} width={90} height={24} color="var(--brand)" />,
              },
            ]}
          />
        </div>
      )}
    </ViewFrame>
  );
}
