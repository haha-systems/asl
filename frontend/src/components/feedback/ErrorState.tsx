import { AlertTriangle } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface ErrorStateProps {
  title?: string;
  message: string;
  action?: ReactNode;
  className?: string;
}

/** Compact explicit error notice referencing semantic fault tokens. */
export function ErrorState({
  title = "Error",
  message,
  action,
  className,
}: ErrorStateProps) {
  return (
    <div
      role="alert"
      className={cn(
        "flex items-start justify-between gap-3 border border-fault/40 bg-fault-subtle rounded-xs px-3 py-2",
        className,
      )}
    >
      <div className="flex items-start gap-2 min-w-0">
        <AlertTriangle className="h-3.5 w-3.5 text-fault shrink-0 mt-0.5" aria-hidden="true" />
        <div className="min-w-0">
          <div className="text-sm font-medium text-fault">{title}</div>
          <div className="text-sm text-ink-secondary break-words">{message}</div>
        </div>
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}
