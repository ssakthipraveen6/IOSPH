export interface DiagnosisEvidence {
  confidence: "low" | "medium" | "high";
  evidence: string[];
  counterEvidence: string[];
  dataGaps: string[];
}

export function DiagnosisEvidencePanel({ diagnosis }: { diagnosis: DiagnosisEvidence }) {
  return (
    <section
      aria-label="Diagnosis evidence"
      style={{
        border: "1px solid var(--line)",
        borderRadius: 8,
        padding: 12,
        background: "var(--panel)",
        display: "flex",
        flexDirection: "column",
        gap: 10,
        fontSize: 12.5,
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <strong style={{ fontSize: 13.5 }}>Diagnosis evidence</strong>
        <span
          style={{
            fontSize: 11,
            fontWeight: 700,
            textTransform: "uppercase",
            padding: "2px 8px",
            borderRadius: 999,
            border: "1px solid var(--line)",
          }}
        >
          confidence: {diagnosis.confidence}
        </span>
      </div>
      <div>
        <div style={{ fontWeight: 600, color: "var(--ok)" }}>Evidence</div>
        {diagnosis.evidence.length === 0 ? (
          <div style={{ color: "var(--muted)" }}>None recorded.</div>
        ) : (
          <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
            {diagnosis.evidence.map((e, i) => (
              <li key={i}>{e}</li>
            ))}
          </ul>
        )}
      </div>
      <div>
        <div style={{ fontWeight: 600, color: "var(--warn)" }}>Counter-evidence</div>
        {diagnosis.counterEvidence.length === 0 ? (
          <div style={{ color: "var(--muted)" }}>None recorded.</div>
        ) : (
          <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
            {diagnosis.counterEvidence.map((e, i) => (
              <li key={i}>{e}</li>
            ))}
          </ul>
        )}
      </div>
      <div>
        <div style={{ fontWeight: 600, color: "var(--muted)" }}>Data gaps</div>
        {diagnosis.dataGaps.length === 0 ? (
          <div style={{ color: "var(--muted)" }}>No gaps detected.</div>
        ) : (
          <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
            {diagnosis.dataGaps.map((g, i) => (
              <li key={i}>{g}</li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
