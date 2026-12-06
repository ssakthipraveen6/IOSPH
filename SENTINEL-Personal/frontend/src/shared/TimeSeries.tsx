import { useEffect, useMemo, useRef, useState } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";
import { EmptyState } from "./EmptyState";

export interface SeriesData {
  label: string;
  points: [number, number | null][];
}

const PALETTE = ["#15803d", "#b45309", "#2563eb", "#b91c1c"];

export function TimeSeries({
  series,
  unit = "",
  height = 180,
}: {
  series: SeriesData[];
  unit?: string;
  height?: number;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const plotRef = useRef<uPlot | null>(null);
  const hasPoints = series.some((s) => s.points.length > 0);
  const seriesKey = series.map((s) => s.label).join("|");

  const alignedData = useMemo<uPlot.AlignedData>(
    () => [series[0]?.points.map((p) => p[0]) ?? [], ...series.map((s) => s.points.map((p) => p[1]))],
    [series]
  );
  const latestDataRef = useRef(alignedData);
  latestDataRef.current = alignedData;

  const [theme, setTheme] = useState(() =>
    typeof document !== "undefined" ? document.documentElement.getAttribute("data-theme") ?? "light" : "light"
  );

  useEffect(() => {
    if (typeof document === "undefined" || typeof MutationObserver === "undefined") return;
    const obs = new MutationObserver(() => {
      setTheme(document.documentElement.getAttribute("data-theme") ?? "light");
    });
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => obs.disconnect();
  }, []);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || !hasPoints) return;

    const cs = getComputedStyle(document.documentElement);
    const axisStroke = cs.getPropertyValue("--muted").trim() || (theme === "dark" ? "#9aa89e" : "#525d56");
    const gridStroke = cs.getPropertyValue("--line").trim() || "rgba(128, 128, 128, 0.2)";

    const plot = new uPlot(
      {
        width: el.clientWidth || 400,
        height,
        axes: [
          { stroke: axisStroke, grid: { stroke: gridStroke, width: 1 } },
          { stroke: axisStroke, grid: { stroke: gridStroke, width: 1 } },
        ],
        series: [
          {},
          ...series.map((s, idx) => ({
            label: unit ? `${s.label} (${unit})` : s.label,
            stroke: PALETTE[idx % PALETTE.length],
            width: 2,
          })),
        ],
      },
      latestDataRef.current,
      el
    );
    plotRef.current = plot;

    return () => {
      plotRef.current = null;
      plot.destroy();
    };
    // Re-create only when layout dimensions, theme, or series definitions change; data updates use setData.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seriesKey, unit, height, hasPoints, theme]);

  useEffect(() => {
    if (plotRef.current && hasPoints) {
      plotRef.current.setData(alignedData);
    }
  }, [alignedData, hasPoints]);

  if (!hasPoints) {
    return <EmptyState message="No data" />;
  }

  return <div ref={containerRef} style={{ width: "100%" }} />;
}
