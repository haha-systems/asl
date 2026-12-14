import { cn } from "@/lib/cn";

export interface ProgressBarProps {
  value: number;
  max: number;
  label?: string;
  showRatio?: boolean;
  tone?: "default" | "warning" | "fault" | "nominal";
  className?: string;
}

const FILL_MAP = {
  default: "bg-ink-secondary",
  nominal: "bg-nominal",
  warning: "bg-warning",
  fault: "bg-fault",
};

/** Compact horizontal bar for resource levels and budget consumption. */
export function ProgressBar({
  value,
  max,
  label,
  showRatio = true,
  tone = "default",
  className,
}: ProgressBarProps) {
  const safeMax = max > 0 ? max : 1;
  const pct = Math.min(100, Math.max(0, (value / safeMax) * 100));

  return (
    <div className={cn("flex flex-col gap-1", className)}>
      {(label || showRatio) && (
        <div className="flex items-center justify-between text-xs">
          {label ? <span className="text-ink-secondary truncate">{label}</span> : <span />}
          {showRatio && (
            <span className="font-mono tabular-nums text-ink-muted">
              {Number.isInteger(value) ? value : value.toFixed(1)} /{" "}
              {Number.isInteger(max) ? max : max.toFixed(1)}
            </span>
          )}
        </div>
      )}
      <div className="h-1.5 w-full bg-surface-2 border border-sep-subtle rounded-xs overflow-hidden">
        <div
          className={cn("h-full transition-[width]", FILL_MAP[tone])}
          style={{ width: `${pct.toFixed(1)}%` }}
        />
      </div>
    </div>
  );
}
