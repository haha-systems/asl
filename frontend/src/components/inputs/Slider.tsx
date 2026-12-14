import { cn } from "@/lib/cn";

export interface SliderProps {
  value: number;
  min: number;
  max: number;
  step?: number;
  onChange: (value: number) => void;
  disabled?: boolean;
  label?: string;
  unit?: string;
}

/** Compact linear range input with tabular numeric readout. */
export function Slider({
  value,
  min,
  max,
  step = 0.05,
  onChange,
  disabled = false,
  label,
  unit,
}: SliderProps) {
  return (
    <div className={cn("flex items-center gap-2", disabled && "opacity-45")}>
      {label && <span className="text-sm text-ink-secondary shrink-0">{label}</span>}
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-full accent-accent cursor-pointer h-1.5"
      />
      <span className="font-mono text-sm tabular-nums text-ink shrink-0 min-w-[44px] text-right">
        {value}
        {unit ?? ""}
      </span>
    </div>
  );
}
