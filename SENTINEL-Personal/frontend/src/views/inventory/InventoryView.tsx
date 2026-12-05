import { useState } from "react";
import { apiFetch } from "../../api/client";
import { readApiError, useApi } from "../../shared/useApi";
import { ViewFrame } from "../../shared/ViewFrame";
import { DiscoveredPanel } from "./DiscoveredPanel";
import { DriftPanel } from "./DriftPanel";

interface InventoryFile {
  app: string;
  file: string;
  error: string | null;
  hosts_file?: string | null;
  hosts_error?: string | null;
}

interface ReloadError {
  file: string;
  message: string;
}

const preStyle = {
  margin: 0,
  padding: 14,
  background: "var(--panel)",
  border: "1px solid var(--line)",
  borderRadius: 8,
  fontSize: 12,
  overflow: "auto",
} as const;

/** Inventory YAML and hosts-file browser with admin Reload now button and load-error display. */
export function InventoryView() {
  const { data, error, loading, reload } = useApi<{ files?: InventoryFile[] }>("/api/inventory/files");
  const [selected, setSelected] = useState<string | null>(null);
  const [content, setContent] = useState("");
  const [hosts, setHosts] = useState<{ file: string; content: string } | null>(null);
  const [reloadErrors, setReloadErrors] = useState<ReloadError[]>([]);
  const [reloadNotice, setReloadNotice] = useState<string | null>(null);
  const [reloadError, setReloadError] = useState<string | null>(null);

  async function openFile(app: string) {
    setSelected(app);
    const r = await apiFetch(`/api/inventory/files/${app}`);
    if (r.ok) {
      const d = await r.json();
      setContent(d.content ?? "");
      setHosts(d.hosts_file ? { file: d.hosts_file, content: d.hosts_content ?? "" } : null);
    }
  }

  async function triggerReload() {
    setReloadError(null);
    setReloadNotice(null);
    const r = await apiFetch("/api/inventory/reload", { method: "POST" });
    if (!r.ok) {
      setReloadError(await readApiError(r));
      return;
    }
    const d = (await r.json()) as { apps: number; components: number; errors?: ReloadError[] };
    setReloadErrors(d.errors ?? []);
    setReloadNotice(`Reloaded ${d.apps} apps and ${d.components} components.`);
    reload();
  }

  const files = data?.files ?? [];

  return (
    <ViewFrame
      title="Inventory"
      loading={loading && !data}
      error={error ?? reloadError}
      actions={
        <button
          type="button"
          onClick={() => void triggerReload()}
          style={{ padding: "6px 12px", borderRadius: 4, border: "1px solid var(--line)", background: "var(--panel)", color: "var(--text)", cursor: "pointer" }}
        >
          Reload now
        </button>
      }
    >
      {reloadNotice && <div role="status" style={{ fontSize: 13, color: "var(--ok)" }}>{reloadNotice}</div>}
      {reloadErrors.length > 0 && (
        <div role="alert" style={{ fontSize: 13, color: "var(--crit)", display: "flex", flexDirection: "column", gap: 4 }}>
          {reloadErrors.map((e, i) => (
            <div key={`${e.file}-${i}`}>
              <strong>{e.file}:</strong> {e.message}
            </div>
          ))}
        </div>
      )}

      <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
        <div style={{ width: 220, display: "flex", flexDirection: "column", gap: 6 }}>
          {files.map((f) => (
            <button
              key={f.app}
              type="button"
              onClick={() => void openFile(f.app)}
              style={{
                textAlign: "left",
                padding: "6px 10px",
                borderRadius: 4,
                border: "1px solid var(--line)",
                background: selected === f.app ? "var(--brand)" : "var(--panel)",
                color: selected === f.app ? "#fff" : "var(--text)",
                cursor: "pointer",
              }}
            >
              {f.file}
              {f.hosts_file && <span style={{ fontSize: 11, opacity: 0.8 }}> + hosts/{f.hosts_file}</span>}
              {(f.error || f.hosts_error) && (
                <span title={f.error ?? f.hosts_error ?? ""} style={{ color: selected === f.app ? "#fff" : "var(--crit)" }}>
                  {" "}(error)
                </span>
              )}
            </button>
          ))}
        </div>
        <div style={{ flex: 1, minWidth: 260, display: "flex", flexDirection: "column", gap: 10 }}>
          <pre style={preStyle}>{content || "Select a file"}</pre>
          {hosts && (
            <>
              <div style={{ fontSize: 13, fontWeight: 600 }}>hosts/{hosts.file}</div>
              <pre aria-label="Hosts file" style={preStyle}>{hosts.content}</pre>
            </>
          )}
        </div>
      </div>
      <DriftPanel />
      <DiscoveredPanel />
    </ViewFrame>
  );
}
