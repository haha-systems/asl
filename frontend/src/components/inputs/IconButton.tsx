import type { ButtonHTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  label: string;
  active?: boolean;
  size?: "xs" | "sm" | "md";
  children: ReactNode;
}

const SIZE_MAP = {
  xs: "h-6 w-6",
  sm: "h-7 w-7",
  md: "h-8 w-8",
};

/** Compact square icon button requiring an accessible `label`. */
export function IconButton({
  label,
  active = false,
  size = "sm",
  type = "button",
  className,
  children,
  ...rest
}: IconButtonProps) {
  return (
    <button
      type={type}
      aria-label={label}
      title={label}
      className={cn(
        "inline-flex items-center justify-center rounded-xs border transition-colors cursor-pointer disabled:opacity-45 disabled:pointer-events-none",
        active
          ? "bg-interactive-active text-ink border-sep-strong"
          : "bg-transparent text-ink-secondary border-transparent hover:bg-interactive hover:text-ink",
        SIZE_MAP[size],
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  );
}
