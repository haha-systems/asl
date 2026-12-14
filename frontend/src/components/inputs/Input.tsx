import type { InputHTMLAttributes } from "react";
import { cn } from "@/lib/cn";

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  mono?: boolean;
  invalid?: boolean;
}

/** Compact single-line text or numeric input. */
export function Input({
  mono = false,
  invalid = false,
  className,
  ...rest
}: InputProps) {
  return (
    <input
      className={cn(
        "h-7 w-full rounded-xs border bg-app px-2 text-base text-ink placeholder:text-ink-muted focus-visible:outline-1 focus-visible:outline-focus disabled:opacity-45",
        invalid ? "border-fault" : "border-sep",
        mono && "font-mono",
        className,
      )}
      {...rest}
    />
  );
}
