import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface CodeProps extends HTMLAttributes<HTMLElement> {
  block?: boolean;
  children?: ReactNode;
}

/** Monospace technical code span or compact preformatted block. */
export function Code({ block = false, className, children, ...rest }: CodeProps) {
  if (block) {
    return (
      <pre
        className={cn(
          "font-mono text-sm text-ink bg-surface-2 border border-sep-subtle rounded-xs p-2 overflow-x-auto whitespace-pre-wrap break-words",
          className,
        )}
        {...rest}
      >
        <code>{children}</code>
      </pre>
    );
  }
  return (
    <code
      className={cn(
        "font-mono text-sm text-ink bg-surface-2 px-1 py-0.5 rounded-xs border border-sep-subtle",
        className,
      )}
      {...rest}
    >
      {children}
    </code>
  );
}
