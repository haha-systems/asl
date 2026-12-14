import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface PanelProps extends HTMLAttributes<HTMLElement> {
  title?: string;
  subtitle?: string;
  actions?: ReactNode;
  tone?: "surface" | "surface-2" | "app";
  padding?: "none" | "compact" | "default";
  children?: ReactNode;
}

const TONE_MAP = {
  surface: "bg-surface",
  "surface-2": "bg-surface-2",
  app: "bg-app",
};

const PAD_MAP = {
  none: "",
  compact: "p-2",
  default: "p-3",
};

/** Flat structural panel with optional compact header bar and actions. */
export function Panel({
  title,
  subtitle,
  actions,
  tone = "surface",
  padding = "default",
  className,
  children,
  ...rest
}: PanelProps) {
  return (
    <section
      className={cn(
        "flex flex-col border border-sep-subtle rounded-xs min-h-0 min-w-0",
        TONE_MAP[tone],
        className,
      )}
      {...rest}
    >
      {(title || actions) && (
        <header className="flex items-center justify-between gap-2 px-3 py-1.5 border-b border-sep-subtle bg-surface-2/60 shrink-0">
          <div className="flex items-baseline gap-2 min-w-0">
            {title && (
              <h3 className="text-sm font-medium text-ink truncate">{title}</h3>
            )}
            {subtitle && (
              <span className="text-xs text-ink-muted truncate">{subtitle}</span>
            )}
          </div>
          {actions && <div className="flex items-center gap-1.5 shrink-0">{actions}</div>}
        </header>
      )}
      <div className={cn("flex-1 min-h-0 min-w-0", PAD_MAP[padding])}>{children}</div>
    </section>
  );
}
