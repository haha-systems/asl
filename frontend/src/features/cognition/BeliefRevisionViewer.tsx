import { EmptyState } from "@/components/feedback/EmptyState";
import { Panel } from "@/components/layout/Panel";
import { Stack } from "@/components/layout/Stack";
import { Caption } from "@/components/typography/Caption";

export interface BeliefRevisionRecord {
  tick: number | null;
  observationId: string;
  revisions: string[];
}

export interface BeliefRevisionViewerProps {
  revisions: readonly BeliefRevisionRecord[];
}

/** Displays reported belief revisions emitted by the participant across observations. */
export function BeliefRevisionViewer({ revisions }: BeliefRevisionViewerProps) {
  return (
    <Panel title={`Reported Belief Revisions (${revisions.length})`}>
      {revisions.length === 0 ? (
        <EmptyState
          title="No Belief Revisions"
          description="Participant belief updates appear here when the model revises earlier claims."
        />
      ) : (
        <Stack gap="2">
          {revisions
            .slice()
            .reverse()
            .slice(0, 12)
            .map((rec, idx) => (
              <div
                key={`${rec.tick}-${idx}`}
                className="border border-sep-subtle bg-warning-subtle/40 rounded-xs p-2"
              >
                <Caption mono className="block mb-1">
                  Tick {rec.tick ?? "—"} · obs {rec.observationId.slice(0, 8) || "—"}
                </Caption>
                <ul className="list-disc pl-4 space-y-0.5 text-sm text-ink">
                  {rec.revisions.map((item, i) => (
                    <li key={i}>{item}</li>
                  ))}
                </ul>
              </div>
            ))}
        </Stack>
      )}
    </Panel>
  );
}
