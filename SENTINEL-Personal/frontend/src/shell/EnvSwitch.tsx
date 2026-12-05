interface EnvSwitchProps {
  environments: string[];
  value: string;
  onChange: (env: string) => void;
}

export function EnvSwitch({ environments, value, onChange }: EnvSwitchProps) {
  return (
    <div role="group" aria-label="Environment" style={{ display: "inline-flex", border: "1px solid var(--line)", borderRadius: 6, overflow: "hidden" }}>
      {environments.map((env) => {
        const active = env === value;
        const label = env === "staging" ? "STG" : env === "stg_demo" ? "DEMO" : "PROD";
        const title =
          env === "staging"
            ? "Show staging data only"
            : env === "stg_demo"
            ? "Sample data for validation (stg_demo)"
            : "Show production data only";
        const bg = active
          ? env === "staging"
            ? "var(--warn)"
            : env === "stg_demo"
            ? "var(--demo)"
            : "var(--crit)"
          : "transparent";
        const fg = active
          ? env === "staging"
            ? "var(--warn-ink)"
            : env === "stg_demo"
            ? "#ffffff"
            : "var(--crit-ink)"
          : "var(--muted)";
        return (
          <button
            key={env}
            type="button"
            onClick={() => onChange(env)}
            aria-pressed={active}
            title={title}
            style={{
              padding: "4px 10px",
              fontSize: 11,
              fontWeight: 700,
              textTransform: "uppercase",
              border: "none",
              cursor: "pointer",
              // PROD in red, STG in amber, DEMO in purple.
              background: bg,
              color: fg,
            }}
          >
            {label}
          </button>
        );
      })}
    </div>
  );
}
