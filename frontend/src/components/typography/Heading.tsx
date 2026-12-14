import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface HeadingProps extends HTMLAttributes<HTMLHeadingElement> {
  level?: 1 | 2 | 3 | 4;
  size?: "sm" | "md" | "lg";
  children?: ReactNode;
}

const SIZE_MAP = {
  sm: "text-sm font-medium",
  md: "text-md font-medium",
  lg: "text-lg font-semibold",
};

/** Compact section and view heading primitive avoiding oversized typography. */
export function Heading({
  level = 2,
  size = level === 1 ? "lg" : level === 2 ? "md" : "sm",
  className,
  children,
  ...rest
}: HeadingProps) {
  const Tag = (`h${level}` as const);
  return (
    <Tag className={cn("text-ink tracking-normal", SIZE_MAP[size], className)} {...rest}>
      {children}
    </Tag>
  );
}
