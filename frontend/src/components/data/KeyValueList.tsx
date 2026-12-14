import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface KeyValueItem {
  key: string;
  label: string;
  value: ReactNode;
  mono?: boolean;
}

export interface KeyValueListProps {
  items: readonly KeyValueItem[];
  dense?: boolean;
  className?: string;
}

/** Aligned monochrome key/value table for telemetry and metadata inspection. */
export function KeyValueList({ items, dense = true, className }: KeyValueListProps) {
  return (
    <dl className={cn("divide-y divide-sep-subtle border-y border-sep-subtle", className)}>
      {items.map((item) => (
        <div
          key={item.key}
          className={cn(
            "flex items-baseline justify-between gap-3",
            dense ? "py-1 px-1.5" : "py-1.5 px-2",
          )}
        >
          <dt className="text-sm text-ink-secondary shrink-0">{item.label}</dt>
          <dd
            className={cn(
              "text-sm text-ink text-right min-w-0 break-all",
              item.mono && "font-mono tabular-nums",
            )}
          >
            {item.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}
