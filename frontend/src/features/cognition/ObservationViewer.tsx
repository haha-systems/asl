import { JSONViewer } from "@/components/data/JSONViewer";
import { KeyValueList } from "@/components/data/KeyValueList";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Panel } from "@/components/layout/Panel";
import { Stack } from "@/components/layout/Stack";
import { Caption } from "@/components/typography/Caption";
import type { ParticipantObservation } from "@/types/api";

export interface ObservationViewerProps {
  observation: ParticipantObservation | null;
}

/** Displays the strict participant-visible Observation boundary. */
export function ObservationViewer({ observation }: ObservationViewerProps) {
  if (!observation) {
    return (
      <Panel title="Participant Observation">
        <EmptyState title="No Observation" description="Run at least one step or start the experiment." />
      </Panel>
    );
  }

  return (
    <Panel
      title="Participant Observation"
      subtitle={`Tick ${observation.tick} · ${observation.observation_id.slice(0, 8)}`}
    >
      <Stack gap="2">
        <Caption mono>
          content_hash: {observation.content_hash.slice(0, 16)} · components:{" "}
          {Object.keys(observation.components).length}
        </Caption>
        <KeyValueList
          items={Object.entries(observation.resources).map(([key, val]) => ({
            key,
            label: key,
            value: typeof val === "number" ? val.toFixed(3) : String(val),
            mono: true,
          }))}
        />
        <JSONViewer data={observation} collapsed maxHeightClass="max-h-56" />
      </Stack>
    </Panel>
  );
}
