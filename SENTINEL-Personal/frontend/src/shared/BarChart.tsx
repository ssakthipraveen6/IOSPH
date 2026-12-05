export interface BarSeries {
  name: string;
  values: Array<number | null>;
}

interface BarChartProps {
  labels: string[];
  series: BarSeries[];
  unit?: string;
}

const PALETTE = ["var(--brand)", "var(--warn)", "var(--crit)", "var(--ok)"];

/** Horizontal SVG bar chart preserving backend sort order; null values render as "no data". */
export function BarChart({ labels, series, unit = "" }: BarChartProps) {
  if (labels.length === 0 || series.length === 0) {
    return <div style={{ color: "var(--muted)", fontSize: 12 }}>No data</div>;
  }

  const allNums = series.flatMap((s) => s.values.filter((v): v is number => v !== null && !Number.isNaN(v)));
  const maxVal = Math.max(1, ...allNums);
  const rowH = 26;
  const labelW = 140;
  const barAreaW = 240;
  const valueW = 72;
  const width = labelW + barAreaW + valueW;
  const height = labels.length * rowH + 8;

  return (
    <div style={{ overflowX: "auto" }}>
      <svg width="100%" viewBox={`0 0 ${width} ${height}`} style={{ maxWidth: width, display: "block" }}>
        {labels.map((label, rowIdx) => {
          const yBase = rowIdx * rowH + 4;
          const primaryVal = series[0]?.values[rowIdx] ?? null;
          return (
            <g key={`${label}-${rowIdx}`}>
              <text
                x={0}
                y={yBase + 16}
                fill="var(--text)"
                fontSize="12"
              >
                {label.length > 20 ? `${label.slice(0, 19)}…` : label}
              </text>
              {primaryVal === null ? (
                <text x={labelW} y={yBase + 16} fill="var(--muted)" fontSize="11">
                  no data
                </text>
              ) : (
                series.map((s, sIdx) => {
                  const val = s.values[rowIdx];
                  if (val === null || val === undefined) return null;
                  const subH = Math.max(6, Math.floor((rowH - 8) / series.length));
                  const barY = yBase + 4 + sIdx * subH;
                  const barW = Math.max(2, Math.round((Math.max(0, val) / maxVal) * barAreaW));
                  return (
                    <rect
                      key={`${s.name}-${sIdx}`}
                      x={labelW}
                      y={barY}
                      width={barW}
                      height={subH - 1}
                      rx={2}
                      fill={PALETTE[sIdx % PALETTE.length]}
                    />
                  );
                })
              )}
              {primaryVal !== null && (
                <text x={labelW + barAreaW + 8} y={yBase + 16} fill="var(--muted)" fontSize="12">
                  {primaryVal}
                  {unit ? ` ${unit}` : ""}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}
