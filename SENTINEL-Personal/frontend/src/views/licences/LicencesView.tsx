import { DataTable } from "../../shared/DataTable";
import { EmptyState } from "../../shared/EmptyState";
import { EntityLink } from "../../shared/EntityLink";
import { KpiStrip } from "../../shared/KpiStrip";
import { StatusPill, type HealthStatus } from "../../shared/StatusPill";
import { useApi } from "../../shared/useApi";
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

function expiryStatus(days: number | null): HealthStatus {
  if (days === null) return "no_data";
  if (days < 7) return "critical";
  if (days < 30) return "warning";
  return "healthy";
}

/** Certificates and licences tables sorted by days remaining. */
export function LicencesView() {
  const { data, error, loading } = useApi<{ certificates?: CertRow[]; licences?: LicenceRow[] }>("/api/licences");

  const certs = [...(data?.certificates ?? [])].sort(
    (a, b) => (a.days_left ?? Number.MAX_SAFE_INTEGER) - (b.days_left ?? Number.MAX_SAFE_INTEGER)
  );
  const licences = [...(data?.licences ?? [])].sort(
    (a, b) => (a.days_left ?? Number.MAX_SAFE_INTEGER) - (b.days_left ?? Number.MAX_SAFE_INTEGER)
  );

  const expiringCerts = certs.filter((c) => c.days_left !== null && c.days_left < 30).length;
  const expiringLic = licences.filter((l) => l.days_left !== null && l.days_left < 30).length;

  return (
    <ViewFrame title="Certificates & licences" loading={loading && !data} error={error}>
      {(certs.length > 0 || licences.length > 0) && (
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
            ]}
          />
        </div>
      )}
    </ViewFrame>
  );
}
