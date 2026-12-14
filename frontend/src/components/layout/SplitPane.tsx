import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface SplitPaneProps {
  orientation?: "horizontal" | "vertical";
  defaultRatio?: number;
  minRatio?: number;
  maxRatio?: number;
  storageKey?: string;
  primary: ReactNode;
  secondary: ReactNode;
  collapsedSecondary?: boolean;
  className?: string;
}

/** Resizable two-pane layout with drag handle and optional persisted split ratio. */
export function SplitPane({
  orientation = "horizontal",
  defaultRatio = 0.65,
  minRatio = 0.25,
  maxRatio = 0.85,
  storageKey,
  primary,
  secondary,
  collapsedSecondary = false,
  className,
}: SplitPaneProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [ratio, setRatio] = useState<number>(() => {
    if (storageKey && typeof window !== "undefined") {
      try {
        const stored = Number(window.localStorage.getItem(storageKey));
        if (!Number.isNaN(stored) && stored >= minRatio && stored <= maxRatio) {
          return stored;
        }
      } catch {
        // Ignore storage read errors.
      }
    }
    return defaultRatio;
  });
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    if (!dragging) {
      return;
    }
    const onMove = (event: PointerEvent) => {
      const container = containerRef.current;
      if (!container) {
        return;
      }
      const rect = container.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) {
        return;
      }
      const raw =
        orientation === "horizontal"
          ? (event.clientX - rect.left) / rect.width
          : (event.clientY - rect.top) / rect.height;
      const clamped = Math.min(maxRatio, Math.max(minRatio, raw));
      setRatio(clamped);
      if (storageKey) {
        try {
          window.localStorage.setItem(storageKey, clamped.toFixed(3));
        } catch {
          // Ignore write failures.
        }
      }
    };
    const onUp = () => setDragging(false);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
  }, [dragging, maxRatio, minRatio, orientation, storageKey]);

  const startDrag = useCallback(() => setDragging(true), []);

  const isHorizontal = orientation === "horizontal";

  if (collapsedSecondary) {
    return (
      <div
        ref={containerRef}
        className={cn("flex flex-1 min-h-0 min-w-0", className)}
      >
        <div className="flex-1 min-h-0 min-w-0 flex flex-col">{primary}</div>
      </div>
    );
  }

  return (
    <div
      ref={containerRef}
      className={cn(
        "flex flex-1 min-h-0 min-w-0",
        isHorizontal ? "flex-row" : "flex-col",
        dragging && "select-none",
        className,
      )}
    >
      <div
        className="min-h-0 min-w-0 flex flex-col overflow-hidden"
        style={{ flexBasis: `${(ratio * 100).toFixed(2)}%`, flexGrow: 0, flexShrink: 0 }}
      >
        {primary}
      </div>
      <div
        role="separator"
        aria-orientation={isHorizontal ? "vertical" : "horizontal"}
        tabIndex={0}
        onPointerDown={startDrag}
        onKeyDown={(e) => {
          if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
            setRatio((prev) => Math.max(minRatio, prev - 0.03));
          } else if (e.key === "ArrowRight" || e.key === "ArrowDown") {
            setRatio((prev) => Math.min(maxRatio, prev + 0.03));
          }
        }}
        className={cn(
          "shrink-0 bg-sep-subtle hover:bg-sep-strong transition-colors focus-visible:bg-focus",
          isHorizontal ? "w-1 cursor-col-resize" : "h-1 cursor-row-resize",
        )}
      />
      <div className="flex-1 min-h-0 min-w-0 flex flex-col overflow-hidden">
        {secondary}
      </div>
    </div>
  );
}
