import { Loader2 } from "lucide-react";
import { cn } from "@/lib/cn";

export interface LoadingStateProps {
  label?: string;
  className?: string;
}

/** Compact loading indicator using semantic muted text. */
export function LoadingState({ label = "Loading...", className }: LoadingStateProps) {
  return (
    <div className={cn("inline-flex items-center gap-2 text-sm text-ink-muted py-2", className)}>
      <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}
