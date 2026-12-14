import { cn } from "@/lib/cn";

export type IndicatorTone = "nominal" | "warning" | "fault" | "offline" | "active" | "neutral";

const DOT_MAP: Record<IndicatorTone, string> = {
  nominal: "bg-nominal",
  warning: "bg-warning",
  fault: "bg-fault",
  offline: "bg-offline",
  active: "bg-active",
  neutral: "bg-ink-muted",
};

const TEXT_MAP: Record<IndicatorTone, string> = {
  nominal: "text-nominal",
  warning: "text-warning",
  fault: "text-fault",
  offline: "text-ink-muted",
  active: "text-active",
  neutral: "text-ink-secondary",
};

const BG_MAP: Record<IndicatorTone, string> = {
  nominal: "bg-nominal-subtle border-nominal/30",
  warning: "bg-warning-subtle border-warning/30",
  fault: "bg-fault-subtle border-fault/30",
  offline: "bg-offline-subtle border-sep",
  active: "bg-active-subtle border-active/30",
  neutral: "bg-surface-2 border-sep-subtle",
};

export interface StatusIndicatorProps {
  tone: IndicatorTone;
  label: string;
  compact?: boolean;
  className?: string;
}

/** Semantic status indicator combining shape, dot, and text label (never color alone). */
export function StatusIndicator({
  tone,
  label,
  compact = false,
  className,
}: StatusIndicatorProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-xs border font-mono uppercase tracking-wide",
        compact ? "px-1.5 py-0.5 text-xs" : "px-2 py-0.5 text-xs",
        BG_MAP[tone],
        TEXT_MAP[tone],
        className,
      )}
    >
      <span className={cn("h-1.5 w-1.5 rounded-full shrink-0", DOT_MAP[tone])} aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
