import type { LabelHTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface LabelProps extends LabelHTMLAttributes<HTMLLabelElement> {
  required?: boolean;
  children?: ReactNode;
}

/** Form and field annotation label at `sm` (11px) scale. */
export function Label({ required = false, className, children, ...rest }: LabelProps) {
  return (
    <label
      className={cn("text-sm font-medium text-ink-secondary inline-flex items-center gap-1", className)}
      {...rest}
    >
      <span>{children}</span>
      {required && <span className="text-fault" aria-hidden="true">*</span>}
    </label>
  );
}
