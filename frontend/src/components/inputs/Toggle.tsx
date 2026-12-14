import { cn } from "@/lib/cn";

export interface ToggleProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label?: string;
  disabled?: boolean;
  id?: string;
}

/** Binary instrument switch without decorative animation bloat. */
export function Toggle({ checked, onChange, label, disabled = false, id }: ToggleProps) {
  return (
    <button
      id={id}
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "inline-flex items-center gap-2 text-base text-ink disabled:opacity-45 disabled:pointer-events-none cursor-pointer",
      )}
    >
      <span
        className={cn(
          "relative inline-flex h-4 w-7 shrink-0 items-center rounded-xs border transition-colors",
          checked ? "bg-accent border-accent" : "bg-surface-2 border-sep",
        )}
      >
        <span
          className={cn(
            "inline-block h-2.5 w-2.5 rounded-xs transition-transform",
            checked ? "translate-x-3.5 bg-accent-fg" : "translate-x-0.5 bg-ink-secondary",
          )}
        />
      </span>
      {label && <span className="text-sm text-ink-secondary">{label}</span>}
    </button>
  );
}
