import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";
import type { SpacingToken } from "./Box";
import { GAP_MAP } from "./Stack";

export interface GridProps extends HTMLAttributes<HTMLDivElement> {
  cols?: 1 | 2 | 3 | 4 | 6 | 12;
  gap?: SpacingToken;
  children?: ReactNode;
}

const COLS_MAP: Record<NonNullable<GridProps["cols"]>, string> = {
  1: "grid-cols-1",
  2: "grid-cols-1 md:grid-cols-2",
  3: "grid-cols-1 md:grid-cols-3",
  4: "grid-cols-2 lg:grid-cols-4",
  6: "grid-cols-2 md:grid-cols-3 lg:grid-cols-6",
  12: "grid-cols-12",
};

/** Responsive grid container with typed column presets. */
export function Grid({ cols = 2, gap = "2", className, children, ...rest }: GridProps) {
  return (
    <div className={cn("grid", COLS_MAP[cols], GAP_MAP[gap], className)} {...rest}>
      {children}
    </div>
  );
}
