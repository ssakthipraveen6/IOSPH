import { apiFetch } from "../../api/client";
import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { EntityLink } from "../../shared/EntityLink";
import { KpiStrip } from "../../shared/KpiStrip";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
import { useRole } from "../../shared/useRole";
import { ViewFrame } from "../../shared/ViewFrame";

interface CertRow extends Record<string, unknown> {
  subject?: string;
  host: string;
  app: string;
  issuer?: string;
  expiry?: string;
  days_left: number | null;
  locations?: string[];
  weak?: boolean;
}

interface LicenceRow extends Record<string, unknown> {
  app: string;
  product: string;
  expiry?: string;
  days_left: number | null;
  seats_used?: number;
  seats_total?: number;
}

interface CredentialRow extends Record<string, unknown> {
  app: string;
  credential: string;
  kind: string;
  source: string;
  safe?: string;
  owner_group?: string;
  used_by?: string[];
  days_left: number | null;
  expiry_unknown?: boolean;
  rotation_ok?: boolean | null;
  mismatch?: boolean;
}

const SOURCE_LABEL: Record<string, string> = {
  cyberark: "CyberArk PVWA",
  cyberark_file: "CyberArk file",
  tls: "TLS endpoint",
  manual: "Manual date",
};

function expiryStatus(days: number | null): HealthStatus {
  if (days === null) return "no_data";
  if (days < 7) return "critical";
  if (days < 30) return "warning";
  return "healthy";
}

interface RenewalRow {
  asset_id: string;
  state: string;
  ticket?: string | null;
  owner?: string | null;
}

const RENEWAL_STATES = ["none", "requested", "issued", "deployed", "verified"] as const;

/** Certificates and licences tables sorted by days remaining. */
export function LicencesView() {
  const { data, error, loading } = useApi<{ certificates?: CertRow[]; licences?: LicenceRow[]; credentials?: CredentialRow[] }>("/api/licences");
  const renewalsApi = useApi<{ renewals?: RenewalRow[] }>("/api/renewals");
  const canEditRenewal = useRole().atLeast("operator");
  const renewalMap = new Map((renewalsApi.data?.renewals ?? []).map((r) => [r.asset_id, r.state]));

  async function saveRenewal(assetId: string, state: string) {
    await apiFetch(`/api/renewals/${encodeURIComponent(assetId)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ state }),
    });
    renewalsApi.reload();
  }

  const certs = [...(data?.certificates ?? [])].sort(
    (a, b) => (a.days_left ?? Number.MAX_SAFE_INTEGER) - (b.days_left ?? Number.MAX_SAFE_INTEGER)
  );
  const licences = [...(data?.licences ?? [])].sort(
    (a, b) => (a.days_left ?? Number.MAX_SAFE_INTEGER) - (b.days_left ?? Number.MAX_SAFE_INTEGER)
  );

  const credentials = data?.credentials ?? [];
  const expiringCerts = certs.filter((c) => c.days_left !== null && c.days_left < 30).length;
  const expiringLic = licences.filter((l) => l.days_left !== null && l.days_left < 30).length;

  return (
    <ViewFrame title="Certificates & licences" loading={loading && !data} error={error}>
      {(certs.length > 0 || licences.length > 0 || credentials.length > 0) && (
        <KpiStrip
          items={[
            { label: "TLS Certificates", value: certs.length, sublabel: "Discovered endpoints", tone: "brand" },
            { label: "Certs Expiring <30d", value: expiringCerts, sublabel: "Renewal required", tone: expiringCerts > 0 ? "crit" : "ok" },
            { label: "Software Licences", value: licences.length, sublabel: "Tracked entitlements", tone: "brand" },
            { label: "Licences <30d", value: expiringLic, sublabel: "Upcoming renewals", tone: expiringLic > 0 ? "warn" : "ok" },
          ]}
        />
      )}
      <h3 style={{ margin: "4px 0 0", fontSize: 15 }}>Certificates</h3>
      {certs.length === 0 && !loading ? (
        <EmptyState message="No TLS certificates reported yet." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={certs}
            columns={[
              { key: "subject", label: "Subject", render: (c) => c.subject || c.app || "—" },
              {
                key: "host",
                label: "Where",
                render: (c) => {
                  const where = c.locations ?? [];
                  if (where.length > 0) return where.length > 2 ? `${where.slice(0, 2).join(", ")} +${where.length - 2} more` : where.join(", ");
                  return c.host ? <EntityLink kind="host" id={c.host} /> : "—";
                },
              },
              { key: "issuer", label: "Issuer", render: (c) => c.issuer || "—" },
              { key: "expiry", label: "Expiry", render: (c) => c.expiry || "—" },
              {
                key: "days_left",
                label: "Days left",
                render: (c) => (c.days_left !== null ? String(Math.round(c.days_left)) : "—"),
              },
              {
                key: "state",
                label: "State",
                render: (c) => (
                  <>
                    <StatusPill status={expiryStatus(c.days_left)} />
                    {c.weak ? <span style={{ marginLeft: 6, fontSize: 12, color: "var(--warn)" }}>weak signature</span> : null}
                  </>
                ),
              },
              {
                key: "renewal",
                label: "Renewal",
                render: (c) => {
                  const assetId = `cert:${c.host || c.subject || c.app}`;
                  return (
                    <select
                      aria-label={`Renewal state for ${c.subject || c.host || c.app}`}
                      value={renewalMap.get(assetId) ?? "none"}
                      onChange={(e) => void saveRenewal(assetId, e.target.value)}
                      disabled={!canEditRenewal}
                      title={canEditRenewal ? undefined : "Operator role needed"}
                      style={{ fontSize: 12, padding: "2px 6px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)" }}
                    >
                      {RENEWAL_STATES.map((st) => (
                        <option key={st} value={st}>
                          {st}
                        </option>
                      ))}
                    </select>
                  );
                },
              },
            ]}
          />
        </div>
      )}

      <h3 style={{ margin: "8px 0 0", fontSize: 15 }}>Licences</h3>
      {licences.length === 0 && !loading ? (
        <EmptyState message="No software licences tracked yet." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={licences}
            columns={[
              { key: "app", label: "App", render: (l) => <EntityLink kind="app" id={l.app} /> },
              { key: "product", label: "Product" },
              { key: "expiry", label: "Expiry", render: (l) => l.expiry || "—" },
              {
                key: "days_left",
                label: "Days left",
                render: (l) => (l.days_left !== null ? String(l.days_left) : "—"),
              },
              {
                key: "seats_used",
                label: "Seats",
                render: (l) =>
                  l.seats_used !== undefined && l.seats_total !== undefined
                    ? `${l.seats_used} / ${l.seats_total}`
                    : "—",
              },
              { key: "state", label: "State", render: (l) => <StatusPill status={expiryStatus(l.days_left)} /> },
              {
                key: "renewal",
                label: "Renewal",
                render: (l) => {
                  const assetId = `licence:${l.app}:${l.product}`;
                  return (
                    <select
                      aria-label={`Renewal state for ${l.product}`}
                      value={renewalMap.get(assetId) ?? "none"}
                      onChange={(e) => void saveRenewal(assetId, e.target.value)}
                      disabled={!canEditRenewal}
                      title={canEditRenewal ? undefined : "Operator role needed"}
                      style={{ fontSize: 12, padding: "2px 6px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)" }}
                    >
                      {RENEWAL_STATES.map((st) => (
                        <option key={st} value={st}>
                          {st}
                        </option>
                      ))}
                    </select>
                  );
                },
              },
            ]}
          />
        </div>
      )}

      <h3 style={{ margin: "8px 0 0", fontSize: 15 }}>Credentials (CyberArk)</h3>
      {credentials.length === 0 && !loading ? (
        <EmptyState message="No credentials listed. Add a credentials: block to the app YAML (see docs/guides/inventory.md)." />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <DataTable
            rows={credentials}
            columns={[
              { key: "app", label: "App", render: (c) => <EntityLink kind="app" id={c.app} /> },
              { key: "credential", label: "Credential" },
              { key: "kind", label: "Kind" },
              { key: "source", label: "Expiry from", render: (c) => SOURCE_LABEL[c.source] ?? c.source ?? "—" },
              { key: "owner_group", label: "Owner", render: (c) => c.owner_group || "—" },
              { key: "used_by", label: "Used by", render: (c) => (c.used_by && c.used_by.length > 0 ? c.used_by.join(", ") : "—") },
              {
                key: "days_left",
                label: "Days left",
                render: (c) => (c.days_left !== null ? String(c.days_left) : c.expiry_unknown ? "unknown" : "—"),
              },
              {
                key: "state",
                label: "State",
                render: (c) => (
                  <>
                    <StatusPill status={expiryStatus(c.days_left)} />
                    {c.rotation_ok === false ? <span style={{ marginLeft: 6, fontSize: 12, color: "var(--warn)" }}>rotation failed</span> : null}
                    {c.mismatch ? <span style={{ marginLeft: 6, fontSize: 12, color: "var(--crit)" }}>served cert differs</span> : null}
                  </>
                ),
              },
            ]}
          />
        </div>
      )}
    </ViewFrame>
  );
}
