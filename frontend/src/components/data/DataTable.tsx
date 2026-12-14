import { useVirtualizer } from "@tanstack/react-virtual";
import { useRef, type ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface DataTableColumn<T> {
  key: string;
  header: string;
  width?: string;
  align?: "left" | "right";
  render: (row: T) => ReactNode;
}

export interface DataTableProps<T> {
  rows: readonly T[];
  columns: readonly DataTableColumn<T>[];
  getRowKey: (row: T, index: number) => string;
  selectedKey?: string | null;
  onRowClick?: (row: T) => void;
  rowHeight?: number;
  emptyMessage?: string;
  maxHeightClass?: string;
  className?: string;
}

/** Virtualized flat monochrome table suitable for large experimental datasets. */
export function DataTable<T>({
  rows,
  columns,
  getRowKey,
  selectedKey,
  onRowClick,
  rowHeight = 28,
  emptyMessage = "No rows available",
  maxHeightClass = "h-64",
  className,
}: DataTableProps<T>) {
  const scrollRef = useRef<HTMLDivElement>(null);

  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => rowHeight,
    overscan: 8,
    initialRect: { width: 800, height: 320 },
  });

  return (
    <div className={cn("border border-sep-subtle rounded-xs bg-surface flex flex-col min-h-0", className)}>
      <div className="flex items-center border-b border-sep-subtle bg-surface-2 px-2 py-1 text-xs font-medium text-ink-secondary shrink-0">
        {columns.map((col) => (
          <div
            key={col.key}
            className={cn(
              "px-1.5 truncate",
              col.align === "right" ? "text-right" : "text-left",
              col.width ?? "flex-1",
            )}
          >
            {col.header}
          </div>
        ))}
      </div>

      {rows.length === 0 ? (
        <div className="px-3 py-4 text-xs text-ink-muted font-mono">{emptyMessage}</div>
      ) : (
        <div ref={scrollRef} className={cn("overflow-y-auto relative", maxHeightClass)}>
          <div className="relative w-full" style={{ height: `${virtualizer.getTotalSize()}px` }}>
            {(virtualizer.getVirtualItems().length > 0
              ? virtualizer.getVirtualItems().map((vRow) => ({
                  index: vRow.index,
                  size: vRow.size,
                  start: vRow.start,
                }))
              : rows.slice(0, 40).map((_, index) => ({
                  index,
                  size: rowHeight,
                  start: index * rowHeight,
                }))
            ).map((vRow) => {
              const row = rows[vRow.index];
              if (row === undefined) {
                return null;
              }
              const rowKey = getRowKey(row, vRow.index);
              const isSelected = selectedKey === rowKey;
              return (
                <div
                  key={rowKey}
                  role={onRowClick ? "button" : undefined}
                  tabIndex={onRowClick ? 0 : undefined}
                  onClick={onRowClick ? () => onRowClick(row) : undefined}
                  onKeyDown={
                    onRowClick
                      ? (e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            onRowClick(row);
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
                    "flex items-center px-2 border-b border-sep-subtle text-sm",
                    onRowClick && "cursor-pointer hover:bg-interactive",
                    isSelected && "bg-interactive-active",
                  )}
                >
                  {columns.map((col) => (
                    <div
                      key={col.key}
                      className={cn(
                        "px-1.5 truncate",
                        col.align === "right" ? "text-right" : "text-left",
                        col.width ?? "flex-1",
                      )}
                    >
                      {col.render(row)}
                    </div>
                  ))}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
