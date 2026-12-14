import { cva, type VariantProps } from "class-variance-authority";
import { Loader2 } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-1.5 font-sans font-medium transition-colors rounded-xs border focus-visible:outline-1 focus-visible:outline-focus disabled:opacity-45 disabled:pointer-events-none select-none cursor-pointer",
  {
    variants: {
      variant: {
        primary: "bg-accent text-accent-fg border-accent hover:bg-accent-hover",
        secondary:
          "bg-interactive text-ink border-sep hover:bg-interactive-hover active:bg-interactive-active",
        ghost:
          "bg-transparent text-ink-secondary border-transparent hover:bg-interactive hover:text-ink",
        danger:
          "bg-fault-subtle text-fault border-fault/40 hover:bg-fault/20",
      },
      size: {
        xs: "h-6 px-2 text-xs",
        sm: "h-7 px-2.5 text-sm",
        md: "h-8 px-3 text-base",
      },
    },
    defaultVariants: {
      variant: "secondary",
      size: "sm",
    },
  },
);

export interface ButtonProps
  extends ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  loading?: boolean;
  children?: ReactNode;
}

/** Flat precision action button with loading and keyboard focus support. */
export function Button({
  variant,
  size,
  loading = false,
  disabled,
  className,
  children,
  type = "button",
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      className={cn(buttonVariants({ variant, size }), className)}
      {...rest}
    >
      {loading && <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />}
      {children}
    </button>
  );
}
