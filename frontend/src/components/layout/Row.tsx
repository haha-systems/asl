import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";
import type { SpacingToken } from "./Box";
import { GAP_MAP } from "./Stack";

export interface RowProps extends HTMLAttributes<HTMLDivElement> {
  gap?: SpacingToken;
  align?: "start" | "center" | "end" | "baseline" | "stretch";
  justify?: "start" | "center" | "end" | "between";
  wrap?: boolean;
  children?: ReactNode;
}

const ALIGN_MAP = {
  start: "items-start",
  center: "items-center",
  end: "items-end",
  baseline: "items-baseline",
  stretch: "items-stretch",
};

const JUSTIFY_MAP = {
  start: "justify-start",
  center: "justify-center",
  end: "justify-end",
  between: "justify-between",
};

/** Horizontal row layout with consistent alignment and spacing. */
export function Row({
  gap = "2",
  align = "center",
  justify = "start",
  wrap = false,
  className,
  children,
  ...rest
}: RowProps) {
  return (
    <div
      className={cn(
        "flex flex-row",
        GAP_MAP[gap],
        ALIGN_MAP[align],
        JUSTIFY_MAP[justify],
        wrap && "flex-wrap",
        className,
      )}
      {...rest}
    >
      {children}
    </div>
  );
}
