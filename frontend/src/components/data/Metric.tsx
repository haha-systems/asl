import { cn } from "@/lib/cn";
import { NumericValue } from "@/components/typography/NumericValue";

export interface MetricProps {
  label: string;
  value: number | string | null | undefined;
  precision?: number;
  unit?: string;
  subtext?: string;
  tone?: "primary" | "secondary" | "muted" | "nominal" | "warning" | "fault";
  size?: "md" | "xl";
  className?: string;
}

/** High-density tabular numeric metric readout with label and unit. */
export function Metric({
  label,
  value,
  precision = 2,
  unit,
  subtext,
  tone = "primary",
  size = "md",
  className,
}: MetricProps) {
  return (
    <div className={cn("flex flex-col gap-0.5 bg-surface-2/50 border border-sep-subtle rounded-xs px-2.5 py-2", className)}>
      <span className="text-xs text-ink-muted truncate">{label}</span>
      <NumericValue value={value} precision={precision} unit={unit} tone={tone} size={size} />
      {subtext && <span className="text-xs text-ink-muted truncate font-mono">{subtext}</span>}
    </div>
  );
}
