import { ChevronDown, ChevronRight } from "lucide-react";
import { useState } from "react";
import { cn } from "@/lib/cn";

export interface JSONViewerProps {
  data: unknown;
  collapsed?: boolean;
  maxHeightClass?: string;
  className?: string;
}

/** Compact formatted JSON inspector with toggleable raw view. */
export function JSONViewer({
  data,
  collapsed = false,
  maxHeightClass = "max-h-72",
  className,
}: JSONViewerProps) {
  const [open, setOpen] = useState(!collapsed);

  let formatted = "";
  try {
    formatted = JSON.stringify(data, null, 2) ?? "null";
  } catch {
    formatted = String(data);
  }

  return (
    <div className={cn("border border-sep-subtle rounded-xs bg-app", className)}>
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="w-full flex items-center justify-between px-2 py-1 text-xs text-ink-secondary hover:bg-interactive cursor-pointer"
      >
        <span className="inline-flex items-center gap-1 font-mono">
          {open ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
          <span>JSON ({formatted.length} chars)</span>
        </span>
        <span className="text-ink-muted">{open ? "Collapse" : "Expand"}</span>
      </button>
      {open && (
        <pre
          className={cn(
            "p-2 font-mono text-xs text-ink overflow-auto border-t border-sep-subtle whitespace-pre-wrap break-words",
            maxHeightClass,
          )}
        >
          {formatted}
        </pre>
      )}
    </div>
  );
}
