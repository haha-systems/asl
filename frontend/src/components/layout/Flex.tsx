import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";
import type { SpacingToken } from "./Box";
import { GAP_MAP } from "./Stack";

export interface FlexProps extends HTMLAttributes<HTMLDivElement> {
  direction?: "row" | "col";
  gap?: SpacingToken;
  grow?: boolean;
  minZero?: boolean;
  children?: ReactNode;
}

/** General flex container for custom split or fluid panels. */
export function Flex({
  direction = "row",
  gap = "0",
  grow = false,
  minZero = false,
  className,
  children,
  ...rest
}: FlexProps) {
  return (
    <div
      className={cn(
        "flex",
        direction === "col" ? "flex-col" : "flex-row",
        GAP_MAP[gap],
        grow && "flex-1",
        minZero && "min-h-0 min-w-0",
        className,
      )}
      {...rest}
    >
      {children}
    </div>
  );
}
