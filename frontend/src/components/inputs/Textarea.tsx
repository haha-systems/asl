import type { TextareaHTMLAttributes } from "react";
import { cn } from "@/lib/cn";

export interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  mono?: boolean;
  invalid?: boolean;
}

/** Multi-line plain text input for instructions and JSON payloads. */
export function Textarea({
  mono = false,
  invalid = false,
  className,
  ...rest
}: TextareaProps) {
  return (
    <textarea
      className={cn(
        "w-full rounded-xs border bg-app p-2 text-base text-ink placeholder:text-ink-muted focus-visible:outline-1 focus-visible:outline-focus disabled:opacity-45 min-h-[64px]",
        invalid ? "border-fault" : "border-sep",
        mono && "font-mono text-sm",
        className,
      )}
      {...rest}
    />
  );
}
