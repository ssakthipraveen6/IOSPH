import { useEffect, useMemo, useRef } from "react";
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

  useEffect(() => {
    const el = containerRef.current;
    if (!el || !hasPoints) return;

    const plot = new uPlot(
      {
        width: el.clientWidth || 400,
        height,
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
    // Re-create only when layout dimensions or series definitions change; data updates use setData.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seriesKey, unit, height, hasPoints]);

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
