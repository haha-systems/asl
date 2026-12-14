import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface CaptionProps extends HTMLAttributes<HTMLSpanElement> {
  mono?: boolean;
  children?: ReactNode;
}

/** Secondary metadata annotation at `xs` (10px) scale. */
export function Caption({ mono = false, className, children, ...rest }: CaptionProps) {
  return (
    <span
      className={cn("text-xs text-ink-muted", mono && "font-mono", className)}
      {...rest}
    >
      {children}
    </span>
  );
}
