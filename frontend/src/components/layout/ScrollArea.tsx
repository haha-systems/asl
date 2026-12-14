import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface ScrollAreaProps extends HTMLAttributes<HTMLDivElement> {
  axis?: "y" | "x" | "both";
  children?: ReactNode;
}

const AXIS_MAP = {
  y: "overflow-y-auto overflow-x-hidden",
  x: "overflow-x-auto overflow-y-hidden",
  both: "overflow-auto",
};

/** Constrained scrollable region with bounded overflow. */
export function ScrollArea({ axis = "y", className, children, ...rest }: ScrollAreaProps) {
  return (
    <div className={cn("min-h-0 min-w-0", AXIS_MAP[axis], className)} {...rest}>
      {children}
    </div>
  );
}
