import { cn } from "@/lib/cn";

export interface RadioOption<T extends string = string> {
  value: T;
  label: string;
  description?: string;
  disabled?: boolean;
}

export interface RadioGroupProps<T extends string = string> {
  name: string;
  value: T;
  onChange: (value: T) => void;
  options: readonly RadioOption<T>[];
  orientation?: "vertical" | "horizontal";
}

/** Compact segmented radio group primitive. */
export function RadioGroup<T extends string = string>({
  name,
  value,
  onChange,
  options,
  orientation = "vertical",
}: RadioGroupProps<T>) {
  return (
    <div
      role="radiogroup"
      className={cn(
        "flex gap-1.5",
        orientation === "vertical" ? "flex-col" : "flex-row flex-wrap",
      )}
    >
      {options.map((opt) => {
        const selected = opt.value === value;
        return (
          <label
            key={opt.value}
            className={cn(
              "inline-flex items-start gap-2 px-2 py-1.5 rounded-xs border text-sm transition-colors",
              selected
                ? "bg-interactive border-sep-strong text-ink"
                : "bg-surface-2 border-sep-subtle text-ink-secondary hover:bg-interactive",
              opt.disabled ? "opacity-45 pointer-events-none" : "cursor-pointer",
            )}
          >
            <input
              type="radio"
              name={name}
              value={opt.value}
              checked={selected}
              disabled={opt.disabled}
              onChange={() => onChange(opt.value)}
              className="sr-only"
            />
            <span
              aria-hidden="true"
              className={cn(
                "mt-0.5 h-3 w-3 shrink-0 rounded-full border flex items-center justify-center",
                selected ? "border-accent" : "border-sep",
              )}
            >
              {selected && <span className="h-1.5 w-1.5 rounded-full bg-accent" />}
            </span>
            <span className="flex flex-col">
              <span className="font-medium leading-tight">{opt.label}</span>
              {opt.description && (
                <span className="text-xs text-ink-muted">{opt.description}</span>
              )}
            </span>
          </label>
        );
      })}
    </div>
  );
}
