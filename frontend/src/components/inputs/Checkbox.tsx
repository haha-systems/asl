import { Check } from "lucide-react";
import { cn } from "@/lib/cn";

export interface CheckboxProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label?: string;
  disabled?: boolean;
  id?: string;
}

/** Compact flat checkbox input. */
export function Checkbox({ checked, onChange, label, disabled = false, id }: CheckboxProps) {
  return (
    <label
      htmlFor={id}
      className={cn(
        "inline-flex items-center gap-2 text-sm text-ink-secondary select-none",
        disabled ? "opacity-45 pointer-events-none" : "cursor-pointer",
      )}
    >
      <input
        id={id}
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="sr-only"
      />
      <span
        aria-hidden="true"
        className={cn(
          "inline-flex h-3.5 w-3.5 items-center justify-center rounded-xs border",
          checked
            ? "bg-accent border-accent text-accent-fg"
            : "bg-surface-2 border-sep text-transparent",
        )}
      >
        <Check className="h-2.5 w-2.5" strokeWidth={2.5} />
      </span>
      {label && <span>{label}</span>}
    </label>
  );
}
