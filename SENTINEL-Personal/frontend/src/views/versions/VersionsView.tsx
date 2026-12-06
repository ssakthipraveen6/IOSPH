import { useState, type ReactNode } from "react";
import { DataTable } from "../../shared/DataTable";
import { Donut, type DonutSlice } from "../../shared/Donut";
import { EmptyState } from "../../shared/EmptyState";
import { EntityLink } from "../../shared/EntityLink";
import { KpiStrip } from "../../shared/KpiStrip";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";

type EolState = "ok" | "near" | "past";

interface VersionEntry extends Record<string, unknown> {
  app: string;
  key: string;
  version: string;
  eol?: EolState;
  eol_date?: string | null;
  updated_at: string;
}

interface HostOs extends Record<string, unknown> {
  host: string;
  app: string;
  group: string;
  os: string;
  version: string | null;
  build: string | null;
  eol: EolState;
  eol_date: string | null;
  drift: boolean;
  expected: string | null;
}

interface Chart {
  category: string;
  title: string;
  slices: DonutSlice[];
}

interface DriftRow extends Record<string, unknown> {
  app: string;
  key: string;
  category: string;
  actual: string;
  expected: string | null;
  reasons?: string[];
}

interface EolRow extends Record<string, unknown> {
  app: string;
  key: string;
  product: string;
  version: string;
  state: EolState;
  date: string | null;
}

interface ConfigDriftRow extends Record<string, unknown> {
  app?: string;
  key?: string;
  detail?: string;
}

interface VersionsData {
  categories?: Record<string, VersionEntry[]>;
  hosts?: HostOs[];
  charts?: Chart[];
  drift?: DriftRow[];
  eol?: EolRow[];
  config_drift?: ConfigDriftRow[];
}

const EOL_TEXT: Record<EolState, string> = { ok: "Supported", near: "Ends within 6 months", past: "Out of support" };
const EOL_PILL: Record<EolState, HealthStatus> = { ok: "healthy", near: "warning", past: "critical" };
const REASON_TEXT: Record<string, string> = { group: "differs from its group", target: "differs from the YAML target" };

function entityLinkFor(app: string, key: string) {
  if (key.includes("/")) return <EntityLink kind="component" id={key} />;
  if (key && key !== app) return <EntityLink kind="host" id={key} />;
  return <EntityLink kind="app" id={app} />;
}

/** Green = the version most run, grey = other versions, amber/red = support ending or ended. */
function colourSlices(slices: DonutSlice[], eolOf: (label: string) => EolState | undefined): DonutSlice[] {
  const greys = ["var(--nodata)", "var(--maint)"];
  return slices.map((s, i) => {
    const eol = eolOf(s.label);
    const color = eol === "past" ? "var(--crit)" : eol === "near" ? "var(--warn)" : i === 0 ? "var(--ok)" : greys[i % 2];
    return { ...s, color };
  });
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <h3 style={{ margin: "8px 0 0", fontSize: 15 }}>{title}</h3>
      {children}
    </section>
  );
}

/** Versions per server OS and product, drift (against the group and YAML targets), end of support. */
export function VersionsView() {
  const { data, error, loading } = useApi<VersionsData>("/api/versions");
  const [osFilter, setOsFilter] = useState<string | null>(null);

  const categories = Object.entries(data?.categories ?? {});
  const hosts = data?.hosts ?? [];
  const drift = data?.drift ?? [];
  const eol = data?.eol ?? [];
  const configDrift = data?.config_drift ?? [];
  const charts = data?.charts ?? [];
  const osEol = new Map(hosts.map((h) => [h.os, h.eol]));
  const entryEol = new Map<string, EolState>(categories.flatMap(([, es]) => es.map((e): [string, EolState] => [`${e.app} ${e.version}`, e.eol ?? "ok"])));
  const driftOf = (cat: string, e: VersionEntry) => drift.find((d) => d.category === cat && d.app === e.app && d.key === e.key);
  const shownHosts = osFilter ? hosts.filter((h) => h.os === osFilter) : hosts;
  const nothing = !loading && categories.length === 0 && hosts.length === 0;

  const eolHostCount = hosts.filter((h) => h.eol === "past" || h.eol === "near").length;
  const hostDriftCount = hosts.filter((h) => h.drift).length + drift.length;

  return (
    <ViewFrame title="Versions & drift" loading={loading && !data} error={error}>
      {!nothing && (
        <KpiStrip
          items={[
            { label: "Tracked Categories", value: categories.length, sublabel: "Product & OS inventories", tone: "brand" },
            { label: "Host OS Count", value: hosts.length, sublabel: "Reported servers", tone: "ok" },
            { label: "OS / Config Drift", value: hostDriftCount, sublabel: "Out-of-baseline items", tone: hostDriftCount > 0 ? "warn" : "ok" },
            { label: "Past / Near EOL", value: eolHostCount, sublabel: "Support lifecycle risk", tone: eolHostCount > 0 ? "crit" : "ok" },
          ]}
        />
      )}
      {nothing ? (
        <EmptyState message="No version facts reported yet. Server OS comes from sentinel-probe; product versions from each app's API." />
      ) : (
        <div data-testid="version-charts" style={{ display: "flex", flexWrap: "wrap", gap: 16 }}>
          {charts.map((c) => (
            <div
              key={c.category}
              style={{ background: "var(--panel)", border: "1px solid var(--line)", borderRadius: 8, padding: 12, minWidth: 260 }}
            >
              <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 8 }}>{c.title}</div>
              <Donut
                slices={colourSlices(c.slices, (label) => (c.category === "os" ? osEol.get(label) : entryEol.get(label)))}
                onSelect={c.category === "os" ? (label) => setOsFilter((cur) => (cur === label ? null : label)) : undefined}
              />
            </div>
          ))}
        </div>
      )}

      {hosts.length > 0 && (
        <Section title={osFilter ? `Servers on ${osFilter}` : `Servers (${hosts.length})`}>
          {osFilter && (
            <button type="button" onClick={() => setOsFilter(null)} style={{ alignSelf: "flex-start", fontSize: 12 }}>
              Show all servers
            </button>
          )}
          <div style={{ overflowX: "auto" }}>
            <DataTable
              rows={shownHosts}
              columns={[
                { key: "host", label: "Server", render: (h) => <EntityLink kind="host" id={h.host} /> },
                { key: "app", label: "App", render: (h) => <EntityLink kind="app" id={h.app} /> },
                { key: "group", label: "Group" },
                { key: "os", label: "OS" },
                { key: "version", label: "Release / build", render: (h) => [h.version, h.build].filter(Boolean).join(" · ") || "—" },
                {
                  key: "eol",
                  label: "Support",
                  render: (h) => (
                    <span title={h.eol_date ? `End of support ${h.eol_date}` : undefined}>
                      <StatusPill status={EOL_PILL[h.eol]} label={EOL_TEXT[h.eol]} />
                    </span>
                  ),
                },
                {
                  key: "drift",
                  label: "Drift",
                  render: (h) => (h.drift ? <StatusPill status="warning" label={`Expected ${h.expected ?? "?"}`} /> : "—"),
                },
              ]}
            />
          </div>
        </Section>
      )}

      {categories.map(([cat, entries]) => (
        <Section key={cat} title={`${cat.charAt(0).toUpperCase()}${cat.slice(1)} versions`}>
          <div style={{ overflowX: "auto" }}>
            <DataTable
              rows={entries}
              columns={[
                { key: "key", label: "Component", render: (e) => entityLinkFor(e.app, e.key) },
                { key: "version", label: "Current version" },
                { key: "target", label: "Target version", render: (e) => driftOf(cat, e)?.expected ?? "—" },
                {
                  key: "state",
                  label: "State",
                  render: (e) => {
                    const state = e.eol ?? "ok";
                    if (state !== "ok") return <StatusPill status={EOL_PILL[state]} label={EOL_TEXT[state]} />;
                    const drifted = Boolean(driftOf(cat, e));
                    return <StatusPill status={drifted ? "warning" : "healthy"} label={drifted ? "Drift" : "OK"} />;
                  },
                },
              ]}
            />
          </div>
        </Section>
      ))}

      <Section title="Version drift">
        {drift.length === 0 && !loading ? (
          <EmptyState message="No version drift detected." />
        ) : (
          <div style={{ overflowX: "auto" }}>
            <DataTable
              rows={drift}
              columns={[
                { key: "key", label: "Server or component", render: (d) => entityLinkFor(d.app, d.key) },
                { key: "category", label: "Category" },
                { key: "actual", label: "Actual" },
                { key: "expected", label: "Expected" },
                { key: "reasons", label: "Why", render: (d) => (d.reasons ?? ["target"]).map((r) => REASON_TEXT[r] ?? r).join(", ") },
              ]}
            />
          </div>
        )}
      </Section>

      <Section title="End of support">
        {eol.length === 0 && !loading ? (
          <EmptyState message="Nothing is out of support or ending support in the next 6 months." />
        ) : (
          <div style={{ overflowX: "auto" }}>
            <DataTable
              rows={eol}
              columns={[
                { key: "key", label: "Server or component", render: (e) => entityLinkFor(e.app, e.key) },
                { key: "product", label: "Product" },
                { key: "version", label: "Version" },
                { key: "date", label: "End of support", render: (e) => e.date ?? "—" },
                { key: "state", label: "State", render: (e) => <StatusPill status={EOL_PILL[e.state]} label={EOL_TEXT[e.state]} /> },
              ]}
            />
          </div>
        )}
      </Section>

      <Section title="Collector config drift">
        {configDrift.length === 0 && !loading ? (
          <EmptyState message="Every collector runs the config SENTINEL rendered for it." />
        ) : (
          <div style={{ overflowX: "auto" }}>
            <DataTable
              rows={configDrift}
              columns={[
                {
                  key: "key",
                  label: "Server",
                  render: (c) => (c.app ? entityLinkFor(c.app, c.key ?? c.app) : String(c.key ?? "—")),
                },
                { key: "detail", label: "Detail" },
              ]}
            />
          </div>
        )}
      </Section>
    </ViewFrame>
  );
}
