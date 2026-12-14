import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface TextProps extends HTMLAttributes<HTMLSpanElement> {
  as?: "p" | "span" | "div";
  size?: "xs" | "sm" | "base" | "md";
  tone?: "primary" | "secondary" | "muted" | "disabled" | "fault" | "warning" | "nominal";
  weight?: "normal" | "medium" | "semibold";
  mono?: boolean;
  truncate?: boolean;
  children?: ReactNode;
}

const SIZE_MAP = {
  xs: "text-xs",
  sm: "text-sm",
  base: "text-base",
  md: "text-md",
};

const TONE_MAP = {
  primary: "text-ink",
  secondary: "text-ink-secondary",
  muted: "text-ink-muted",
  disabled: "text-ink-disabled",
  fault: "text-fault",
  warning: "text-warning",
  nominal: "text-nominal",
};

const WEIGHT_MAP = {
  normal: "font-normal",
  medium: "font-medium",
  semibold: "font-semibold",
};

/** Compact semantic body text primitive. */
export function Text({
  as = "span",
  size = "base",
  tone = "primary",
  weight = "normal",
  mono = false,
  truncate = false,
  className,
  children,
  ...rest
}: TextProps) {
  const Component = as;
  return (
    <Component
      className={cn(
        SIZE_MAP[size],
        TONE_MAP[tone],
        WEIGHT_MAP[weight],
        mono && "font-mono",
        truncate && "truncate",
        className,
      )}
      {...rest}
    >
      {children}
    </Component>
  );
}
