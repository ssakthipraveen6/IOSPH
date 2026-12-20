import { useCallback, useMemo, useState } from "react";
import { apiFetch } from "../../api/client";
import { Skeleton } from "../../shared/Skeleton";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { formatTime } from "../../shared/time";

export interface SwitchEntry {
  key: string;
  label: string;
  on: boolean;
  source: string;
  by: string | null;
  at: string | null;
  reason: string | null;
  until: string | null;
  locked_by_yaml: boolean;
  yaml_file: string | null;
  region: string | null;
}

export interface AppSwitchGroup extends SwitchEntry {
  regions: string[];
  components: SwitchEntry[];
  node_groups: SwitchEntry[];
  checks: SwitchEntry[];
  log_rules: SwitchEntry[];
  signals: SwitchEntry[];
  log_patterns: SwitchEntry[];
}

export interface SwitchesTree {
  views: SwitchEntry[];
  collectors: SwitchEntry[];
  jobs: SwitchEntry[];
  correlation_rules: SwitchEntry[];
  apps: Record<string, AppSwitchGroup>;
}

function SwitchRow({
  kind,
  entry,
  onUpdate,
  onValidationError,
}: {
  kind: string;
  entry: SwitchEntry;
  onUpdate: (kind: string, key: string, on: boolean, reason: string, until: string | null) => Promise<void>;
  onValidationError: (msg: string) => void;
}) {
  const [reason, setReason] = useState(entry.reason ?? "");
  const [reasonMissing, setReasonMissing] = useState(false);
  const [pauseHours, setPauseHours] = useState<string>("");
  const [customUntil, setCustomUntil] = useState("");
  const [busy, setBusy] = useState(false);

  async function handleToggle() {
    const nextOn = !entry.on;
    const trimmed = reason.trim();
    if (!nextOn && !trimmed) {
      setReasonMissing(true);
      onValidationError(`Reason is mandatory when disabling ${kind} "${entry.key}".`);
      return;
    }
    setReasonMissing(false);
    const effectiveReason = trimmed || "Re-enabled from Features";
    setBusy(true);
    try {
      await onUpdate(kind, entry.key, nextOn, effectiveReason, null);
    } finally {
      setBusy(false);
    }
  }

  async function handlePause(hoursOrCustom: string) {
    setPauseHours(hoursOrCustom);
    if (!hoursOrCustom || hoursOrCustom === "custom") return;
    const trimmed = reason.trim();
    if (!trimmed) {
      setReasonMissing(true);
      setPauseHours("");
      onValidationError(`Reason is mandatory when pausing ${kind} "${entry.key}".`);
      return;
    }
    setReasonMissing(false);
    const hours = Number(hoursOrCustom);
    const until = new Date(Date.now() + hours * 3600 * 1000).toISOString();
    setBusy(true);
    try {
      await onUpdate(kind, entry.key, false, trimmed, until);
    } finally {
      setBusy(false);
    }
  }

  async function handleCustomPause() {
    if (!customUntil) return;
    const trimmed = reason.trim();
    if (!trimmed) {
      setReasonMissing(true);
      onValidationError(`Reason is mandatory when pausing ${kind} "${entry.key}".`);
      return;
    }
    setReasonMissing(false);
    const until = new Date(customUntil).toISOString();
    setBusy(true);
    try {
      await onUpdate(kind, entry.key, false, trimmed, until);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      data-testid={`switch-row-${kind}-${entry.key}`}
      style={{
        display: "grid",
        gridTemplateColumns: "1fr 180px 140px 100px",
        gap: 8,
        alignItems: "center",
        padding: "8px 10px",
        borderBottom: "1px solid var(--line)",
        fontSize: 13,
      }}
    >
      <div>
        <div style={{ fontWeight: 600, display: "flex", alignItems: "center", gap: 8 }}>
          <span>{entry.label}</span>
          <span style={{ color: "var(--muted)", fontWeight: 400, fontSize: 12 }}>{entry.key}</span>
          {entry.locked_by_yaml && (
            <span
              title={`Locked off in ${entry.yaml_file ?? "YAML"}`}
              style={{
                fontSize: 11,
                padding: "1px 6px",
                borderRadius: 4,
                background: "var(--bg)",
                border: "1px solid var(--line)",
                color: "var(--muted)",
              }}
            >
              Locked ({entry.yaml_file})
            </span>
          )}
          {entry.until && !entry.on && (
            <span style={{ fontSize: 11, color: "var(--warn)" }}>
              Paused until {formatTime(entry.until, "short")}
            </span>
          )}
        </div>
        {(entry.by || entry.reason || !entry.on) && (
          <div style={{ fontSize: 11, color: entry.on ? "var(--muted)" : "var(--crit)", marginTop: 2, fontWeight: entry.on ? 400 : 600 }}>
            {!entry.on ? `Disabled by ${entry.by ?? "system"}` : entry.by ? `Changed by ${entry.by}` : ""}
            {entry.at ? ` on ${formatTime(entry.at, "short")}` : ""}
            {entry.reason ? ` — ${entry.reason}` : ""}
          </div>
        )}
      </div>

      <input
        type="text"
        placeholder={entry.on ? "Reason (required to disable)..." : "Reason..."}
        aria-label={`Reason for ${kind} ${entry.key}`}
        value={reason}
        onChange={(e) => {
          setReason(e.target.value);
          if (reasonMissing && e.target.value.trim()) setReasonMissing(false);
        }}
        disabled={entry.locked_by_yaml || busy}
        style={{
          padding: "4px 8px",
          border: `1px solid ${reasonMissing ? "var(--crit)" : "var(--line)"}`,
          borderRadius: 4,
          background: "var(--panel)",
          color: "var(--text)",
          fontSize: 12,
        }}
      />

      <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
        <select
          aria-label={`Pause ${kind} ${entry.key}`}
          value={pauseHours}
          disabled={entry.locked_by_yaml || busy}
          onChange={(e) => void handlePause(e.target.value)}
          style={{
            padding: "4px 6px",
            border: "1px solid var(--line)",
            borderRadius: 4,
            background: "var(--panel)",
            color: "var(--text)",
            fontSize: 12,
          }}
        >
          <option value="">Pause for...</option>
          <option value="1">1 h</option>
          <option value="4">4 h</option>
          <option value="24">24 h</option>
          <option value="custom">Until date...</option>
        </select>
        {pauseHours === "custom" && (
          <input
            type="datetime-local"
            value={customUntil}
            onChange={(e) => setCustomUntil(e.target.value)}
            onBlur={() => void handleCustomPause()}
            style={{ fontSize: 11 }}
          />
        )}
      </div>

      <button
        type="button"
        disabled={entry.locked_by_yaml || busy}
        aria-label={`Toggle ${kind} ${entry.key}`}
        onClick={() => void handleToggle()}
        style={{
          padding: "5px 10px",
          borderRadius: 4,
          border: "none",
          cursor: entry.locked_by_yaml ? "not-allowed" : "pointer",
          background: entry.on ? "var(--ok)" : "var(--muted)",
          color: entry.on ? "var(--ok-ink)" : "var(--nodata-ink)",
          fontWeight: 600,
          fontSize: 12,
          opacity: entry.locked_by_yaml ? 0.5 : 1,
        }}
      >
        {entry.on ? "ON" : "OFF"}
      </button>
    </div>
  );
}

export function FeaturesView() {
  const switchesApi = useApi<SwitchesTree>("/api/switches");
  const tree = switchesApi.data;
  const [search, setSearch] = useState("");
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({
    views: true,
    collectors: true,
    jobs: true,
    correlation_rules: true,
  });
  const [error, setError] = useState<string | null>(null);

  async function updateSwitch(
    kind: string,
    key: string,
    on: boolean,
    reason: string,
    until: string | null
  ) {
    setError(null);
    const r = await apiFetch(`/api/switches/${kind}/${key}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ on, reason, until }),
    });
    if (!r.ok) {
      const body = await r.json().catch(() => ({}));
      setError(body.detail ?? `Failed to update ${kind}:${key}`);
      return;
    }
    switchesApi.reload();
    window.dispatchEvent(new CustomEvent("sentinel:switches-updated"));
  }

  async function bulkRegion(app: AppSwitchGroup, region: string, on: boolean) {
    const reason = on ? `Re-enabled ${region}` : `Bulk switched off ${region}`;
    const items: Array<[string, SwitchEntry]> = [
      ...app.components.filter((c) => c.region === region).map((c): [string, SwitchEntry] => ["component", c]),
      ...app.node_groups.filter((g) => g.region === region).map((g): [string, SwitchEntry] => ["group", g]),
    ];
    for (const [kind, entry] of items) {
      if (!entry.locked_by_yaml) {
        await updateSwitch(kind, entry.key, on, reason, null);
      }
    }
  }

  const q = search.trim().toLowerCase();

  const matches = useCallback(
    (entry: SwitchEntry) =>
      !q || entry.label.toLowerCase().includes(q) || entry.key.toLowerCase().includes(q),
    [q]
  );

  const sections = useMemo(() => {
    if (!tree) return [];
    return [
      { id: "views", title: "Views", kind: "view", items: tree.views.filter(matches) },
      { id: "collectors", title: "Collectors", kind: "collector", items: tree.collectors.filter(matches) },
      { id: "jobs", title: "Jobs", kind: "job", items: tree.jobs.filter(matches) },
      {
        id: "correlation_rules",
        title: "Correlation rules",
        kind: "correlation_rule",
        items: tree.correlation_rules.filter(matches),
      },
    ];
  }, [tree, matches]);

  function toggleGroup(id: string) {
    setOpenGroups((prev) => ({ ...prev, [id]: !prev[id] }));
  }

  return (
    <ViewFrame
      title="Features & Switches"
      loading={switchesApi.loading && !tree}
      error={error ?? switchesApi.error}
      actions={
        <input
          type="search"
          placeholder="Filter views, jobs, apps..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          style={{
            width: 280,
            padding: "6px 10px",
            border: "1px solid var(--line)",
            borderRadius: 4,
            background: "var(--panel)",
            color: "var(--text)",
            fontSize: 13,
          }}
        />
      }
    >
      {!tree && switchesApi.loading ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <Skeleton width="100%" height={48} radius={6} />
          <Skeleton width="100%" height={48} radius={6} />
          <Skeleton width="100%" height={48} radius={6} />
        </div>
      ) : null}

      {tree && tree.views.some((v) => !v.on) && (
        <div
          role="status"
          data-testid="disabled-views-banner"
          style={{
            padding: "10px 14px",
            border: "1px solid var(--warn)",
            borderLeft: "4px solid var(--warn)",
            borderRadius: 6,
            background: "var(--panel)",
            fontSize: 13,
          }}
        >
          <div style={{ fontWeight: 700, color: "var(--warn)", marginBottom: 4 }}>
            Disabled views ({tree.views.filter((v) => !v.on).length})
          </div>
          <ul style={{ margin: 0, paddingLeft: 18, display: "flex", flexDirection: "column", gap: 2 }}>
            {tree.views
              .filter((v) => !v.on)
              .map((v) => (
                <li key={v.key} style={{ color: "var(--text)" }}>
                  <strong>{v.label}</strong> — disabled by <strong>{v.by ?? "system"}</strong>
                  {v.at ? ` on ${formatTime(v.at, "short")}` : ""}
                  {v.reason ? ` (${v.reason})` : ""}
                  {v.until ? ` · resumes ${formatTime(v.until, "short")}` : ""}
                </li>
              ))}
          </ul>
        </div>
      )}

      {sections.map((sec) => {
        if (q && sec.items.length === 0) return null;
        const isOpen = Boolean(openGroups[sec.id] || q);
        return (
          <div key={sec.id} style={{ border: "1px solid var(--line)", borderRadius: 6, background: "var(--panel)" }}>
            <button
              type="button"
              onClick={() => toggleGroup(sec.id)}
              style={{
                width: "100%",
                textAlign: "left",
                padding: "10px 12px",
                background: "transparent",
                border: "none",
                color: "var(--text)",
                fontWeight: 700,
                fontSize: 14,
                cursor: "pointer",
                display: "flex",
                justifyContent: "space-between",
              }}
            >
              <span>{sec.title} ({sec.items.length})</span>
              <span>{isOpen ? "▾" : "▸"}</span>
            </button>
            {isOpen &&
              sec.items.map((item) => (
                <SwitchRow
                  key={item.key}
                  kind={sec.kind}
                  entry={item}
                  onUpdate={updateSwitch}
                  onValidationError={setError}
                />
              ))}
          </div>
        );
      })}

      {Object.entries(tree?.apps ?? {}).map(([appId, app]) => {
        const subItems: Array<[string, SwitchEntry]> = [
          ...app.components.map((c): [string, SwitchEntry] => ["component", c]),
          ...app.node_groups.map((g): [string, SwitchEntry] => ["group", g]),
          ...app.checks.map((c): [string, SwitchEntry] => ["check", c]),
          ...app.log_rules.map((l): [string, SwitchEntry] => ["log_rule", l]),
          ...app.signals.map((s): [string, SwitchEntry] => ["signal", s]),
          ...app.log_patterns.map((p): [string, SwitchEntry] => ["log_pattern", p]),
        ];
        const filteredSubs = subItems.filter(([, e]) => matches(e));
        if (q && !matches(app) && filteredSubs.length === 0) return null;
        const isOpen = Boolean(openGroups[`app:${appId}`] || q);

        return (
          <div key={appId} style={{ border: "1px solid var(--line)", borderRadius: 6, background: "var(--panel)" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "8px 12px", borderBottom: isOpen ? "1px solid var(--line)" : "none" }}>
              <button
                type="button"
                onClick={() => toggleGroup(`app:${appId}`)}
                style={{
                  background: "transparent",
                  border: "none",
                  color: "var(--text)",
                  fontWeight: 700,
                  fontSize: 14,
                  cursor: "pointer",
                }}
              >
                {isOpen ? "▾" : "▸"} App: {app.label} ({appId})
              </button>
              {app.regions.length > 0 && (
                <div style={{ display: "flex", gap: 6 }}>
                  {app.regions.map((reg) => (
                    <button
                      key={reg}
                      type="button"
                      onClick={() => void bulkRegion(app, reg, false)}
                      style={{
                        fontSize: 11,
                        padding: "3px 8px",
                        border: "1px solid var(--line)",
                        borderRadius: 4,
                        background: "var(--bg)",
                        color: "var(--text)",
                        cursor: "pointer",
                      }}
                    >
                      Disable {reg.toUpperCase()}
                    </button>
                  ))}
                </div>
              )}
            </div>
            {isOpen && (
              <div>
                <SwitchRow kind="app" entry={app} onUpdate={updateSwitch} onValidationError={setError} />
                {filteredSubs.map(([kind, entry]) => (
                  <SwitchRow
                    key={`${kind}:${entry.key}`}
                    kind={kind}
                    entry={entry}
                    onUpdate={updateSwitch}
                    onValidationError={setError}
                  />
                ))}
              </div>
            )}
          </div>
        );
      })}
    </ViewFrame>
  );
}
