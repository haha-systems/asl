import { useMemo } from "react";
import { cn } from "@/lib/cn";

export interface TimeSeriesPoint {
  x: number;
  y: number;
}

export interface TimeSeriesSeries {
  id: string;
  label: string;
  points: readonly TimeSeriesPoint[];
  tone?: "primary" | "secondary" | "fault" | "warning" | "nominal";
  dashed?: boolean;
}

export interface TimeSeriesChartProps {
  title?: string;
  series: readonly TimeSeriesSeries[];
  height?: number;
  unit?: string;
  maxRenderPoints?: number;
  markers?: readonly { x: number; label: string }[];
  className?: string;
}

const STROKE_VAR: Record<NonNullable<TimeSeriesSeries["tone"]>, string> = {
  primary: "var(--asl-text-primary)",
  secondary: "var(--asl-text-muted)",
  fault: "var(--asl-status-fault)",
  warning: "var(--asl-status-warning)",
  nominal: "var(--asl-status-nominal)",
};

function downsamplePoints(
  points: readonly TimeSeriesPoint[],
  maxPoints: number,
): readonly TimeSeriesPoint[] {
  if (points.length <= maxPoints || maxPoints < 4) {
    return points;
  }
  const bucketSize = Math.ceil(points.length / maxPoints);
  const reduced: TimeSeriesPoint[] = [];
  for (let i = 0; i < points.length; i += bucketSize) {
    const slice = points.slice(i, i + bucketSize);
    const first = slice[0];
    if (!first) {
      continue;
    }
    if (slice.length === 1) {
      reduced.push(first);
      continue;
    }
    let minPt = first;
    let maxPt = first;
    for (const pt of slice) {
      if (pt.y < minPt.y) minPt = pt;
      if (pt.y > maxPt.y) maxPt = pt;
    }
    if (minPt.x <= maxPt.x) {
      reduced.push(minPt);
      if (maxPt !== minPt) reduced.push(maxPt);
    } else {
      reduced.push(maxPt);
      if (maxPt !== minPt) reduced.push(minPt);
    }
  }
  return reduced;
}

/** Monochrome SVG time-series chart with bucket downsampling for long runs. */
export function TimeSeriesChart({
  title,
  series,
  height = 140,
  unit,
  maxRenderPoints = 240,
  markers = [],
  className,
}: TimeSeriesChartProps) {
  const width = 460;
  const padLeft = 42;
  const padRight = 10;
  const padTop = 10;
  const padBottom = 20;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const { minX, maxX, minY, maxY, renderedSeries } = useMemo(() => {
    let loX = Infinity;
    let hiX = -Infinity;
    let loY = Infinity;
    let hiY = -Infinity;

    const downsampled = series.map((s) => {
      const pts = downsamplePoints(s.points, maxRenderPoints);
      for (const pt of pts) {
        if (pt.x < loX) loX = pt.x;
        if (pt.x > hiX) hiX = pt.x;
        if (pt.y < loY) loY = pt.y;
        if (pt.y > hiY) hiY = pt.y;
      }
      return { ...s, points: pts };
    });

    if (!Number.isFinite(loX)) {
      loX = 0;
      hiX = 1;
      loY = 0;
      hiY = 1;
    }
    if (loX === hiX) hiX = loX + 1;
    if (loY === hiY) {
      loY -= 1;
      hiY += 1;
    } else {
      const pad = (hiY - loY) * 0.08;
      loY -= pad;
      hiY += pad;
    }

    return { minX: loX, maxX: hiX, minY: loY, maxY: hiY, renderedSeries: downsampled };
  }, [maxRenderPoints, series]);

  const toSvgX = (x: number) => padLeft + ((x - minX) / (maxX - minX)) * plotW;
  const toSvgY = (y: number) => padTop + plotH - ((y - minY) / (maxY - minY)) * plotH;

  const hasPoints = renderedSeries.some((s) => s.points.length > 0);

  return (
    <div className={cn("flex flex-col gap-1 border border-sep-subtle rounded-xs bg-surface p-2", className)}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-medium text-ink truncate">
          {title ?? "Series"}
          {unit ? ` (${unit})` : ""}
        </span>
        <div className="flex items-center gap-3 flex-wrap">
          {renderedSeries.map((s) => {
            const latest = s.points[s.points.length - 1];
            return (
              <span key={s.id} className="inline-flex items-center gap-1.5 text-xs text-ink-secondary font-mono">
                <span
                  className="inline-block w-2.5 h-0.5"
                  style={{ backgroundColor: STROKE_VAR[s.tone ?? "primary"] }}
                />
                <span>{s.label}</span>
                {latest && (
                  <span className="text-ink tabular-nums">{latest.y.toFixed(2)}</span>
                )}
              </span>
            );
          })}
        </div>
      </div>

      {!hasPoints ? (
        <div
          className="flex items-center justify-center text-xs text-ink-muted font-mono bg-app/50 border border-sep-subtle"
          style={{ height }}
        >
          No observations recorded
        </div>
      ) : (
        <svg viewBox={`0 0 ${width} ${height}`} className="w-full overflow-visible" role="img" aria-label={title ?? "Time series chart"}>
          {[0, 0.5, 1].map((frac) => {
            const yVal = minY + (maxY - minY) * frac;
            const yPos = toSvgY(yVal);
            return (
              <g key={frac}>
                <line
                  x1={padLeft}
                  y1={yPos}
                  x2={width - padRight}
                  y2={yPos}
                  stroke="var(--asl-border-subtle)"
                  strokeWidth={1}
                />
                <text
                  x={padLeft - 4}
                  y={yPos + 3}
                  textAnchor="end"
                  fill="var(--asl-text-muted)"
                  fontSize="9"
                  fontFamily="var(--asl-font-mono)"
                >
                  {Math.abs(yVal) >= 100 ? yVal.toFixed(0) : yVal.toFixed(1)}
                </text>
              </g>
            );
          })}

          {markers.map((marker) => {
            if (marker.x < minX || marker.x > maxX) return null;
            const mx = toSvgX(marker.x);
            return (
              <g key={`${marker.x}-${marker.label}`}>
                <line
                  x1={mx}
                  y1={padTop}
                  x2={mx}
                  y2={padTop + plotH}
                  stroke="var(--asl-status-warning)"
                  strokeDasharray="2 2"
                  strokeWidth={1}
                />
              </g>
            );
          })}

          {renderedSeries.map((s) => {
            if (s.points.length === 0) return null;
            const d = s.points
              .map((pt, idx) => `${idx === 0 ? "M" : "L"}${toSvgX(pt.x).toFixed(1)},${toSvgY(pt.y).toFixed(1)}`)
              .join(" ");
            return (
              <path
                key={s.id}
                d={d}
                fill="none"
                stroke={STROKE_VAR[s.tone ?? "primary"]}
                strokeWidth={1.5}
                strokeDasharray={s.dashed ? "4 2" : undefined}
              />
            );
          })}

          <text
            x={padLeft}
            y={height - 4}
            fill="var(--asl-text-muted)"
            fontSize="9"
            fontFamily="var(--asl-font-mono)"
          >
            T{Math.round(minX)}
          </text>
          <text
            x={width - padRight}
            y={height - 4}
            textAnchor="end"
            fill="var(--asl-text-muted)"
            fontSize="9"
            fontFamily="var(--asl-font-mono)"
          >
            T{Math.round(maxX)}
          </text>
        </svg>
      )}
    </div>
  );
}
