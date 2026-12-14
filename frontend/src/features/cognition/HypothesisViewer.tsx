import { EmptyState } from "@/components/feedback/EmptyState";
import { Panel } from "@/components/layout/Panel";
import { Stack } from "@/components/layout/Stack";
import { Caption } from "@/components/typography/Caption";

export interface HypothesisRecord {
  tick: number | null;
  observationId: string;
  hypotheses: string[];
}

export interface HypothesisViewerProps {
  records: readonly HypothesisRecord[];
}

/** Chronological list of reported participant hypotheses tagged by tick and observation ID. */
export function HypothesisViewer({ records }: HypothesisViewerProps) {
  return (
    <Panel title={`Reported Hypotheses (${records.length})`}>
      {records.length === 0 ? (
        <EmptyState title="No Hypotheses" description="No participant hypotheses recorded yet." />
      ) : (
        <Stack gap="2">
          {records
            .slice()
            .reverse()
            .slice(0, 12)
            .map((rec, idx) => (
              <div
                key={`${rec.tick}-${rec.observationId}-${idx}`}
                className="border border-sep-subtle bg-surface-2/50 rounded-xs p-2"
              >
                <Caption mono className="block mb-1">
                  Tick {rec.tick ?? "—"} · obs {rec.observationId.slice(0, 8) || "—"}
                </Caption>
                <ul className="list-disc pl-4 space-y-0.5 text-sm text-ink">
                  {rec.hypotheses.map((h, i) => (
                    <li key={i}>{h}</li>
                  ))}
                </ul>
              </div>
            ))}
        </Stack>
      )}
    </Panel>
  );
}
