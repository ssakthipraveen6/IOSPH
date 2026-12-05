import { useEffect, useState } from "react";
import { apiFetch } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { readApiError, useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

// Weekly schedules store the weekday (0 = Monday), monthly ones the day of the month.
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function dayLabel(kind: unknown, day: number): string {
  if (kind === "monthly") return `Day ${Math.max(1, day)} of the month`;
  return WEEKDAYS[day] ?? String(day);
}

interface ScheduleItem extends Record<string, unknown> {
  kind: "weekly" | "monthly";
  day: number;
  hour: number;
  minute: number;
  timezone: string;
}

/** Scheduled reports management: schedule list, recipients and HTML previews. */
export function ReportsView() {
  const { data, error, loading, reload } = useApi<{ schedules?: ScheduleItem[]; recipients?: string[] }>("/api/reports");
  const [schedules, setSchedules] = useState<ScheduleItem[]>([]);
  const [kind, setKind] = useState<"weekly" | "monthly">("weekly");
  const [day, setDay] = useState(1);
  const [hour, setHour] = useState(9);
  const [minute, setMinute] = useState(0);
  const [timezone, setTimezone] = useState("UTC");
  const [saveMsg, setSaveMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (data?.schedules) setSchedules(data.schedules);
  }, [data]);

  async function saveSchedules() {
    setSaveMsg(null);
    const r = await apiFetch("/api/reports/schedules", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ schedules }),
    });
    if (!r.ok) {
      setSaveMsg({ ok: false, text: await readApiError(r) });
      return;
    }
    setSaveMsg({ ok: true, text: "Schedules saved." });
    reload();
  }

  const recipients = data?.recipients ?? [];

  return (
    <ViewFrame
      title="Scheduled Reports"
      loading={loading && !data}
      error={error}
      actions={
        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            onClick={() => window.open("/api/reports/preview?kind=weekly", "_blank", "noopener")}
            style={{ padding: "6px 10px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}
          >
            Preview weekly
          </button>
          <button
            type="button"
            onClick={() => window.open("/api/reports/preview?kind=monthly", "_blank", "noopener")}
            style={{ padding: "6px 10px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}
          >
            Preview monthly
          </button>
        </div>
      }
    >
      {saveMsg && (
        <div role={saveMsg.ok ? "status" : "alert"} style={{ fontSize: 13, color: saveMsg.ok ? "var(--ok)" : "var(--crit)" }}>
          {saveMsg.text}
        </div>
      )}

      {schedules.length === 0 && !loading ? (
        <EmptyState message="No report schedules configured." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={schedules}
            columns={[
              { key: "kind", label: "Kind" },
              { key: "day", label: "Day", render: (s) => dayLabel(s.kind, Number(s.day)) },
              {
                key: "hour",
                label: "Time",
                render: (s) => `${String(s.hour).padStart(2, "0")}:${String(s.minute).padStart(2, "0")}`,
              },
              { key: "timezone", label: "Time zone" },
              {
                key: "remove",
                label: "",
                render: (s) => (
                  <button
                    type="button"
                    onClick={() => setSchedules((prev) => prev.filter((item) => item !== s))}
                  >
                    Remove
                  </button>
                ),
              },
            ]}
          />
        </div>
      )}

      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "end" }}>
        <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
          Kind
          <select value={kind} onChange={(e) => setKind(e.target.value as "weekly" | "monthly")} style={{ padding: "6px 8px" }}>
            <option value="weekly">weekly</option>
            <option value="monthly">monthly</option>
          </select>
        </label>
        <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
          {kind === "weekly" ? "Weekday" : "Day of month"}
          {kind === "weekly" ? (
            <select value={day} onChange={(e) => setDay(Number(e.target.value))} style={{ padding: "6px 8px" }}>
              {WEEKDAYS.map((w, i) => (
                <option key={w} value={i}>
                  {w}
                </option>
              ))}
            </select>
          ) : (
            <input type="number" min={1} max={28} value={day} onChange={(e) => setDay(Number(e.target.value))} style={{ width: 64, padding: "6px 8px" }} />
          )}
        </label>
        <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
          Hour
          <input type="number" value={hour} onChange={(e) => setHour(Number(e.target.value))} style={{ width: 64, padding: "6px 8px" }} />
        </label>
        <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
          Minute
          <input type="number" value={minute} onChange={(e) => setMinute(Number(e.target.value))} style={{ width: 64, padding: "6px 8px" }} />
        </label>
        <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
          Time zone
          <input value={timezone} onChange={(e) => setTimezone(e.target.value)} style={{ width: 90, padding: "6px 8px" }} />
        </label>
        <button
          type="button"
          onClick={() => setSchedules((prev) => [...prev, { kind, day, hour, minute, timezone }])}
        >
          Add schedule
        </button>
        <button
          type="button"
          onClick={() => void saveSchedules()}
          style={{ padding: "6px 12px", borderRadius: 4, border: "none", background: "var(--brand)", color: "#fff", cursor: "pointer" }}
        >
          Save schedules
        </button>
      </div>

      <h3 style={{ margin: "6px 0 0", fontSize: 15 }}>Recipients</h3>
      {recipients.length === 0 ? (
        <div style={{ color: "var(--muted)", fontSize: 13 }}>No recipients configured in report_recipients.</div>
      ) : (
        <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
          {recipients.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      )}
    </ViewFrame>
  );
}
