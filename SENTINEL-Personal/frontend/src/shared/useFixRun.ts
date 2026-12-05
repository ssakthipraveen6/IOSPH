import { useEffect, useRef, useState } from "react";
import { apiFetch } from "../api/client";
import { readApiError } from "./useApi";

export interface FixRunOutput {
  state: string;
  output_tail: string;
}

/** Shared hook to trigger an approved fix action run and poll until completion. */
export function useFixRun(onDone?: () => void) {
  const [runOutputs, setRunOutputs] = useState<Record<string, FixRunOutput>>({});
  const [runError, setRunError] = useState<{ id: string; text: string } | null>(null);
  const timersRef = useRef<number[]>([]);

  useEffect(() => {
    const timers = timersRef.current;
    return () => {
      timers.forEach((t) => window.clearInterval(t));
    };
  }, []);

  async function runFix(id: string) {
    setRunError(null);
    const r = await apiFetch(`/api/actions/${id}/run`, { method: "POST" });
    if (!r.ok) {
      setRunError({ id, text: await readApiError(r) });
      return;
    }
    const d = await r.json();
    const runId = d.run_id ?? d.id;
    let state = d.state ?? "done";
    let outputTail = d.output_tail ?? "";
    setRunOutputs((prev) => ({ ...prev, [id]: { state, output_tail: outputTail } }));
    if (state === "running" && runId) {
      const timer = window.setInterval(async () => {
        const poll = await apiFetch(`/api/actions/runs/${runId}`);
        if (poll.ok) {
          const pd = await poll.json();
          state = pd.state ?? state;
          outputTail = pd.output_tail ?? outputTail;
          setRunOutputs((prev) => ({ ...prev, [id]: { state, output_tail: outputTail } }));
          if (state !== "running") {
            window.clearInterval(timer);
            onDone?.();
          }
        }
      }, 3000);
      timersRef.current.push(timer);
      return;
    }
    onDone?.();
  }

  return { runOutputs, runError, runFix };
}
