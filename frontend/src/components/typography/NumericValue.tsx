import type { HTMLAttributes } from "react";
import { cn } from "@/lib/cn";

export interface NumericValueProps extends HTMLAttributes<HTMLSpanElement> {
  value: number | string | null | undefined;
  precision?: number;
  unit?: string;
  size?: "sm" | "base" | "md" | "xl";
  tone?: "primary" | "secondary" | "muted" | "nominal" | "warning" | "fault";
  placeholder?: string;
}

const SIZE_MAP = {
  sm: "text-sm",
  base: "text-base",
  md: "text-md",
  xl: "text-xl",
};

const TONE_MAP = {
  primary: "text-ink",
  secondary: "text-ink-secondary",
  muted: "text-ink-muted",
  nominal: "text-nominal",
  warning: "text-warning",
  fault: "text-fault",
};

/** Tabular monospace numeric readout with explicit missing-value placeholder. */
export function NumericValue({
  value,
  precision = 2,
  unit,
  size = "base",
  tone = "primary",
  placeholder = "—",
  className,
  ...rest
}: NumericValueProps) {
  let formatted = placeholder;
  if (typeof value === "number" && Number.isFinite(value)) {
    formatted = Number.isInteger(value) && precision === 0
      ? value.toString()
      : value.toFixed(precision);
  } else if (typeof value === "string" && value.length > 0) {
    formatted = value;
  }

  return (
    <span
      className={cn(
        "font-mono tabular-nums inline-flex items-baseline gap-1",
        SIZE_MAP[size],
        TONE_MAP[tone],
        className,
      )}
      {...rest}
    >
      <span>{formatted}</span>
      {unit && formatted !== placeholder && (
        <span className="text-xs text-ink-muted font-normal">{unit}</span>
      )}
    </span>
  );
}
