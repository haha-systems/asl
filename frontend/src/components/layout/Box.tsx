import type { HTMLAttributes, ReactNode } from "react";
import { cn } from "@/lib/cn";

export type SpacingToken = "0" | "1" | "2" | "3" | "4" | "6";
export type SurfaceTone = "none" | "app" | "surface" | "surface-2" | "interactive";

const PAD_MAP: Record<SpacingToken, string> = {
  "0": "p-0",
  "1": "p-1",
  "2": "p-2",
  "3": "p-3",
  "4": "p-4",
  "6": "p-6",
};

const SURFACE_MAP: Record<SurfaceTone, string> = {
  none: "",
  app: "bg-app",
  surface: "bg-surface",
  "surface-2": "bg-surface-2",
  interactive: "bg-interactive",
};

export interface BoxProps extends HTMLAttributes<HTMLDivElement> {
  padding?: SpacingToken;
  surface?: SurfaceTone;
  bordered?: boolean;
  children?: ReactNode;
}

/** Foundational container primitive with semantic surface and padding props. */
export function Box({
  padding = "0",
  surface = "none",
  bordered = false,
  className,
  children,
  ...rest
}: BoxProps) {
  return (
    <div
      className={cn(
        PAD_MAP[padding],
        SURFACE_MAP[surface],
        bordered && "border border-sep-subtle",
        className,
      )}
      {...rest}
    >
      {children}
    </div>
  );
}
