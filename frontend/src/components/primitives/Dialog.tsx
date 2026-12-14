import { X } from "lucide-react";
import { useEffect, type ReactNode } from "react";
import { cn } from "@/lib/cn";
import { IconButton } from "@/components/inputs/IconButton";

export interface DialogProps {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  footer?: ReactNode;
  width?: "sm" | "md" | "lg";
  children: ReactNode;
}

const WIDTH_MAP = {
  sm: "max-w-md",
  md: "max-w-xl",
  lg: "max-w-3xl",
};

/** Modal dialog container with Escape close and monochrome flat framing. */
export function Dialog({
  open,
  onClose,
  title,
  description,
  footer,
  width = "md",
  children,
}: DialogProps) {
  useEffect(() => {
    if (!open) {
      return;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-overlay p-4"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={onClose}
    >
      <div
        className={cn(
          "w-full rounded-xs border border-sep bg-surface flex flex-col max-h-[88vh]",
          WIDTH_MAP[width],
        )}
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-start justify-between gap-3 border-b border-sep-subtle px-4 py-2.5 bg-surface-2">
          <div>
            <h2 className="text-md font-medium text-ink">{title}</h2>
            {description && <p className="text-xs text-ink-muted mt-0.5">{description}</p>}
          </div>
          <IconButton label="Close dialog" size="xs" onClick={onClose}>
            <X className="h-3.5 w-3.5" />
          </IconButton>
        </header>
        <div className="flex-1 overflow-y-auto p-4">{children}</div>
        {footer && (
          <footer className="flex items-center justify-end gap-2 border-t border-sep-subtle px-4 py-2 bg-surface-2/60">
            {footer}
          </footer>
        )}
      </div>
    </div>
  );
}
