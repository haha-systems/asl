import { useVirtualizer } from "@tanstack/react-virtual";
import { useRef, type ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface TimelineEntry {
  id: string;
  primary: ReactNode;
  secondary?: ReactNode;
  badge?: ReactNode;
  meta?: ReactNode;
}

export interface TimelineProps {
  entries: readonly TimelineEntry[];
  selectedId?: string | null;
  onSelect?: (id: string) => void;
  rowHeight?: number;
  emptyMessage?: string;
  className?: string;
}

/** Virtualized chronological event list independent of experiment domain types. */
export function Timeline({
  entries,
  selectedId,
  onSelect,
  rowHeight = 32,
  emptyMessage = "No timeline entries",
  className,
}: TimelineProps) {
  const scrollRef = useRef<HTMLDivElement>(null);

  const virtualizer = useVirtualizer({
    count: entries.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => rowHeight,
    overscan: 10,
    initialRect: { width: 800, height: 360 },
  });

  if (entries.length === 0) {
    return (
      <div className={cn("px-3 py-4 text-xs text-ink-muted font-mono", className)}>
        {emptyMessage}
      </div>
    );
  }

  return (
    <div ref={scrollRef} className={cn("overflow-y-auto flex-1 min-h-0 relative", className)}>
      <div className="relative w-full" style={{ height: `${virtualizer.getTotalSize()}px` }}>
        {(virtualizer.getVirtualItems().length > 0
          ? virtualizer.getVirtualItems().map((vRow) => ({
              index: vRow.index,
              size: vRow.size,
              start: vRow.start,
            }))
          : entries.slice(0, 40).map((_, index) => ({
              index,
              size: rowHeight,
              start: index * rowHeight,
            }))
        ).map((vRow) => {
          const item = entries[vRow.index];
          if (!item) {
            return null;
          }
          const selected = selectedId === item.id;
          return (
            <div
              key={item.id}
              role={onSelect ? "button" : undefined}
              tabIndex={onSelect ? 0 : undefined}
              onClick={onSelect ? () => onSelect(item.id) : undefined}
              onKeyDown={
                onSelect
                  ? (e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelect(item.id);
                      }
                    }
                  : undefined
              }
              style={{
                position: "absolute",
                top: 0,
                left: 0,
                width: "100%",
                height: `${vRow.size}px`,
                transform: `translateY(${vRow.start}px)`,
              }}
              className={cn(
                "flex items-center justify-between gap-2 px-2.5 border-b border-sep-subtle text-sm",
                onSelect && "cursor-pointer hover:bg-interactive",
                selected && "bg-interactive-active",
              )}
            >
              <div className="flex items-center gap-2 min-w-0">
                {item.meta}
                {item.badge}
                <span className="text-ink truncate">{item.primary}</span>
              </div>
              {item.secondary && (
                <div className="text-xs text-ink-muted shrink-0 font-mono">{item.secondary}</div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
