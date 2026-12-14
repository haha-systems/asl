import type { SelectHTMLAttributes } from "react";
import { cn } from "@/lib/cn";

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  options: readonly SelectOption[];
}

/** Accessible native select styled to match compact dark/light surface tokens. */
export function Select({ options, className, ...rest }: SelectProps) {
  return (
    <select
      className={cn(
        "h-7 w-full rounded-xs border border-sep bg-app px-2 text-base text-ink focus-visible:outline-1 focus-visible:outline-focus disabled:opacity-45",
        className,
      )}
      {...rest}
    >
      {options.map((option) => (
        <option key={option.value} value={option.value} disabled={option.disabled}>
          {option.label}
        </option>
      ))}
    </select>
  );
}
