import type { HTMLAttributes } from "react";
import { cn } from "@/lib/cn";

export interface DividerProps extends HTMLAttributes<HTMLDivElement> {
  orientation?: "horizontal" | "vertical";
  strong?: boolean;
}

/** Minimal 1px separator line respecting semantic divider tokens. */
export function Divider({
  orientation = "horizontal",
  strong = false,
  className,
  ...rest
}: DividerProps) {
  return (
    <div
      role="separator"
      aria-orientation={orientation}
      className={cn(
        strong ? "bg-sep-default" : "bg-sep-subtle",
        orientation === "horizontal" ? "h-px w-full shrink-0" : "w-px h-full shrink-0",
        className,
      )}
      {...rest}
    />
  );
}
