import { useState } from "react";
import { apiFetch } from "../api/client";
import { readApiError } from "./useApi";
import { useRole } from "./useRole";

interface FixRequestButtonProps {
  componentId: string;
  actionId: string;
  label?: string;
  disabled?: boolean;
  onRequested?: () => void;
}

/** Button that submits a fix-action approval request and displays inline status/error. */
export function FixRequestButton({
  componentId,
  actionId,
  label = "Request",
  disabled = false,
  onRequested,
}: FixRequestButtonProps) {
  const [status, setStatus] = useState<{ ok: boolean; text: string } | null>(null);
  const canRequest = useRole().atLeast("operator");

  async function submit() {
    setStatus(null);
    const r = await apiFetch("/api/actions/request", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ component_id: componentId, action_id: actionId }),
    });
    if (!r.ok) {
      setStatus({ ok: false, text: await readApiError(r) });
      return;
    }
    const body = (await r.json().catch(() => ({}))) as { duplicate?: boolean };
    setStatus({ ok: true, text: body.duplicate ? "This action already has an open request." : "Request sent for approval." });
    onRequested?.();
  }

  if (!canRequest) {
    return <span style={{ fontSize: 12, color: "var(--muted)" }}>Operator role needed</span>;
  }

  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
      <button
        type="button"
        disabled={disabled}
        onClick={() => void submit()}
        style={{
          padding: "4px 10px",
          borderRadius: 4,
          border: "1px solid var(--line)",
          background: "var(--panel)",
          color: "var(--text)",
          cursor: disabled ? "not-allowed" : "pointer",
          opacity: disabled ? 0.55 : 1,
        }}
      >
        {label}
      </button>
      {status && (
        <span
          role={status.ok ? "status" : "alert"}
          style={{ fontSize: 12, color: status.ok ? "var(--ok)" : "var(--crit)" }}
        >
          {status.text}
        </span>
      )}
    </span>
  );
}
