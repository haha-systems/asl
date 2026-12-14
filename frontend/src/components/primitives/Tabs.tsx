import { type ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface TabItem<T extends string = string> {
  id: T;
  label: string;
  count?: number;
  disabled?: boolean;
}

export interface TabsProps<T extends string = string> {
  items: readonly TabItem<T>[];
  value: T;
  onChange: (next: T) => void;
  rightSlot?: ReactNode;
  className?: string;
}

/** Compact flat horizontal tab strip with subtle bottom border indicator. */
export function Tabs<T extends string = string>({
  items,
  value,
  onChange,
  rightSlot,
  className,
}: TabsProps<T>) {
  return (
    <div
      role="tablist"
      className={cn(
        "flex items-center justify-between border-b border-sep-subtle bg-surface px-2 shrink-0",
        className,
      )}
    >
      <div className="flex items-center gap-0.5 overflow-x-auto">
        {items.map((item) => {
          const active = item.id === value;
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={active}
              disabled={item.disabled}
              onClick={() => onChange(item.id)}
              className={cn(
                "px-2.5 py-1.5 text-sm font-medium border-b-2 transition-colors whitespace-nowrap cursor-pointer disabled:opacity-45 disabled:pointer-events-none",
                active
                  ? "border-accent text-ink"
                  : "border-transparent text-ink-secondary hover:text-ink",
              )}
            >
              <span>{item.label}</span>
              {typeof item.count === "number" && (
                <span className="ml-1.5 font-mono text-xs text-ink-muted tabular-nums">
                  {item.count}
                </span>
              )}
            </button>
          );
        })}
      </div>
      {rightSlot && <div className="flex items-center gap-1.5 shrink-0">{rightSlot}</div>}
    </div>
  );
}
