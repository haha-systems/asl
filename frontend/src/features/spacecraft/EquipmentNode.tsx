import { cn } from "@/lib/cn";
import { StatusIndicator, type IndicatorTone } from "@/components/data/StatusIndicator";
import type { SpacecraftComponentSnapshot } from "@/types/api";

export function stateToTone(operatingState: string): IndicatorTone {
  const s = operatingState.toLowerCase();
  if (s === "faulted" || s === "depleted" || s === "unpowered") return "fault";
  if (s === "degraded") return "warning";
  if (s === "standby" || s === "offline") return "offline";
  if (s === "online" || s === "nominal" || s === "firing") return "nominal";
  return "neutral";
}

export interface EquipmentNodeProps {
  component: SpacecraftComponentSnapshot;
  selected: boolean;
  onSelect: (id: string) => void;
  primaryMetricLabel?: string;
  primaryMetricValue?: string;
}

/** Compact monochrome equipment tile for grid or inspection overview. */
export function EquipmentNode({
  component,
  selected,
  onSelect,
  primaryMetricLabel,
  primaryMetricValue,
}: EquipmentNodeProps) {
  const tone = stateToTone(component.operating_state);
  const faultCode = component.internal_state?.fault_code;
  const hasFault = typeof faultCode === "string" && faultCode !== "none";

  return (
    <button
      type="button"
      onClick={() => onSelect(component.component_id)}
      className={cn(
        "text-left border rounded-xs p-2 transition-colors cursor-pointer bg-surface flex flex-col gap-1",
        selected ? "border-focus bg-interactive" : "border-sep-subtle hover:bg-interactive/60",
      )}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-sm font-medium text-ink truncate">
          {component.component_id}
        </span>
        <StatusIndicator tone={tone} label={component.operating_state} compact />
      </div>
      <div className="flex items-center justify-between text-xs text-ink-muted">
        <span className="truncate">{component.component_type}</span>
        {primaryMetricValue && (
          <span className="font-mono tabular-nums text-ink-secondary">
            {primaryMetricLabel ? `${primaryMetricLabel} ` : ""}
            {primaryMetricValue}
          </span>
        )}
      </div>
      {hasFault && (
        <span className="font-mono text-xs text-fault truncate">fault: {String(faultCode)}</span>
      )}
    </button>
  );
}
