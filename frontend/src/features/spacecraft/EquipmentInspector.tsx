import { KeyValueList } from "@/components/data/KeyValueList";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Panel } from "@/components/layout/Panel";
import { Stack } from "@/components/layout/Stack";
import { Caption } from "@/components/typography/Caption";
import { Heading } from "@/components/typography/Heading";
import { stateToTone } from "./EquipmentNode";
import type { SpacecraftComponentSnapshot, SpacecraftStateSnapshot } from "@/types/api";

export interface EquipmentInspectorProps {
  component: SpacecraftComponentSnapshot | null;
  connections: SpacecraftStateSnapshot["connections"];
}

function formatProp(value: boolean | number | string): string {
  if (typeof value === "number") {
    if (Math.abs(value) >= 1000) return value.toFixed(1);
    if (Math.abs(value) < 0.01 && value !== 0) return value.toExponential(2);
    return value.toFixed(3).replace(/\.?0+$/, "");
  }
  return String(value);
}

/** Detailed inspector panel for one selected spacecraft component (researcher view). */
export function EquipmentInspector({ component, connections }: EquipmentInspectorProps) {
  if (!component) {
    return (
      <Panel title="Equipment Inspector" className="h-full">
        <EmptyState
          title="No Component Selected"
          description="Select any node in the topology or equipment list to inspect its telemetry, faults, and connections."
        />
      </Panel>
    );
  }

  const upstream = connections.filter((c) => c.target_id === component.component_id);
  const downstream = connections.filter((c) => c.source_id === component.component_id);

  return (
    <Panel
      title={component.component_id}
      subtitle={component.component_type}
      actions={
        <StatusIndicator
          tone={stateToTone(component.operating_state)}
          label={component.operating_state}
          compact
        />
      }
      className="h-full"
    >
      <Stack gap="3">
        <div>
          <Heading level={4} size="sm" className="mb-1">
            Telemetry Properties
          </Heading>
          <KeyValueList
            items={Object.entries(component.properties).map(([key, val]) => ({
              key,
              label: key,
              value: formatProp(val),
              mono: true,
            }))}
          />
        </div>

        <div>
          <Heading level={4} size="sm" className="mb-1">
            Internal State (Researcher Ground Truth)
          </Heading>
          <Caption className="block mb-1">
            Hidden from autonomous participant unless exposed via scenario filter.
          </Caption>
          <KeyValueList
            items={Object.entries(component.internal_state).map(([key, val]) => ({
              key,
              label: key,
              value: formatProp(val),
              mono: true,
            }))}
          />
        </div>

        <div>
          <Heading level={4} size="sm" className="mb-1">
            Supported Commands
          </Heading>
          <div className="flex flex-wrap gap-1">
            {component.supported_actions.map((act) => (
              <span
                key={act}
                className="font-mono text-xs px-1.5 py-0.5 border border-sep rounded-xs bg-surface-2 text-ink"
              >
                {act}
              </span>
            ))}
          </div>
        </div>

        <div>
          <Heading level={4} size="sm" className="mb-1">
            Dependencies ({upstream.length} in / {downstream.length} out)
          </Heading>
          <div className="flex flex-col gap-1 text-xs font-mono text-ink-secondary">
            {upstream.map((c) => (
              <div key={`in-${c.source_id}-${c.connection_type}`}>
                {c.source_id} --[{c.connection_type}]--&gt; {c.target_id}
              </div>
            ))}
            {downstream.map((c) => (
              <div key={`out-${c.target_id}-${c.connection_type}`}>
                {c.source_id} --[{c.connection_type}]--&gt; {c.target_id}
              </div>
            ))}
          </div>
        </div>
      </Stack>
    </Panel>
  );
}
