import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";
import type { SpacingToken } from "./Box";

export const GAP_MAP: Record<SpacingToken, string> = {
  "0": "gap-0",
  "1": "gap-1",
  "2": "gap-2",
  "3": "gap-3",
  "4": "gap-4",
  "6": "gap-6",
};

export interface StackProps extends HTMLAttributes<HTMLDivElement> {
  gap?: SpacingToken;
  align?: "start" | "center" | "end" | "stretch";
  children?: ReactNode;
}

const ALIGN_MAP = {
  start: "items-start",
  center: "items-center",
  end: "items-end",
  stretch: "items-stretch",
};

/** Vertical stack layout with consistent gap tokens. */
export function Stack({
  gap = "2",
  align = "stretch",
  className,
  children,
  ...rest
}: StackProps) {
  return (
    <div className={cn("flex flex-col", GAP_MAP[gap], ALIGN_MAP[align], className)} {...rest}>
      {children}
    </div>
  );
}
