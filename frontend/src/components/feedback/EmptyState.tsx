import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface EmptyStateProps {
  title: string;
  description?: string;
  action?: ReactNode;
  className?: string;
}

/** Explicit monochrome empty-state notice without decorative filler. */
export function EmptyState({ title, description, action, className }: EmptyStateProps) {
  return (
    <div
      className={cn(
        "flex flex-col items-start justify-center gap-1.5 border border-sep-subtle bg-surface-2/40 rounded-xs p-4",
        className,
      )}
    >
      <div className="text-sm font-medium text-ink">{title}</div>
      {description && <p className="text-sm text-ink-secondary">{description}</p>}
      {action && <div className="pt-1">{action}</div>}
    </div>
  );
}
