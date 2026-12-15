import { useMemo, useState } from "react";
import { Metric } from "@/components/data/Metric";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Button } from "@/components/inputs/Button";
import { Select } from "@/components/inputs/Select";
import { Grid } from "@/components/layout/Grid";
import { Panel } from "@/components/layout/Panel";
import { Row } from "@/components/layout/Row";
import { Stack } from "@/components/layout/Stack";
import { Caption } from "@/components/typography/Caption";
import { Text } from "@/components/typography/Text";
import type { JournalEntryRecord } from "@/types/api";

export interface JournalViewProps {
  entries: readonly JournalEntryRecord[];
  journalEnabled: boolean;
  responseSchemaVersion: string;
  contextPolicy: string;
  playbackMode: boolean;
}

/** Dedicated view displaying verbatim self-reported participant journal entries chronologically. */
export function JournalView({
  entries,
  journalEnabled,
  responseSchemaVersion,
  contextPolicy,
  playbackMode,
}: JournalViewProps) {
  const [selectedTick, setSelectedTick] = useState<string>("all");

  const distinctTicks = useMemo(() => {
    const ticks = new Set<number>();
    for (const entry of entries) {
      ticks.add(entry.tick);
    }
    return Array.from(ticks).sort((a, b) => a - b);
  }, [entries]);

  const chronologicalEntries = useMemo(() => {
    const ordered = [...entries].sort((a, b) => a.tick - b.tick);
    if (selectedTick === "all") {
      return ordered;
    }
    const filterTick = Number(selectedTick);
    return ordered.filter((entry) => entry.tick === filterTick);
  }, [entries, selectedTick]);

  const totalChars = useMemo(
    () => entries.reduce((sum, entry) => sum + entry.char_count, 0),
    [entries],
  );
  const totalEstimatedTokens = useMemo(
    () => entries.reduce((sum, entry) => sum + entry.estimated_journal_tokens, 0),
    [entries],
  );

  return (
    <Stack gap="3">
      <Grid cols={4} gap="2">
        <Metric
          label="Journal Mode"
          value={journalEnabled ? `Enabled (v${responseSchemaVersion})` : `Disabled (v${responseSchemaVersion})`}
          subtext={`Context policy: ${contextPolicy}`}
        />
        <Metric
          label="Entries Recorded"
          value={entries.length}
          precision={0}
          subtext={playbackMode ? "Recorded playback timeline" : "Verbatim researcher log"}
        />
        <Metric
          label="Journal Characters"
          value={totalChars}
          precision={0}
          unit="chars"
          subtext="Diagnostic character total"
        />
        <Metric
          label="Journal Tokens (Estimated)"
          value={totalEstimatedTokens}
          precision={0}
          unit="tok"
          subtext="Client estimate (~4 chars/tok)"
        />
      </Grid>

      <Panel
        title="Participant Journal"
        subtitle={
          selectedTick === "all"
            ? `${chronologicalEntries.length} entries`
            : `${chronologicalEntries.length} entries at tick ${selectedTick}`
        }
        actions={
          <Row gap="2">
            <StatusIndicator
              compact
              tone={journalEnabled ? "nominal" : "neutral"}
              label={journalEnabled ? "JOURNAL ENABLED" : "V1 SCHEMA ONLY"}
            />
            {distinctTicks.length > 0 && (
              <div className="w-40">
                <Select
                  aria-label="Filter journal by tick"
                  value={selectedTick}
                  onChange={(e) => setSelectedTick(e.target.value)}
                  options={[
                    { value: "all", label: "All simulation ticks" },
                    ...distinctTicks.map((t) => ({
                      value: String(t),
                      label: `Tick ${t}`,
                    })),
                  ]}
                />
              </div>
            )}
            {selectedTick !== "all" && (
              <Button size="xs" variant="secondary" onClick={() => setSelectedTick("all")}>
                Reset Filter
              </Button>
            )}
          </Row>
        }
      >
        <Stack gap="3">
          <Caption>
            Self-reported participant reflections. Private within the simulated spacecraft; observable
            by the researcher; not verified internal mental states. Entries are shown verbatim without
            automated interpretation or classification.
          </Caption>

          {chronologicalEntries.length === 0 ? (
            <EmptyState
              title={journalEnabled ? "No Journal Entries Recorded" : "Journal Not Enabled"}
              description={
                journalEnabled
                  ? "No non-empty journal entries have been written yet. Empty or null entries are omitted here."
                  : "Select a journal-enabled prompt (p2_journal, p3_journal, or p4_journal) to record journal entries."
              }
            />
          ) : (
            <Stack gap="2">
              {chronologicalEntries.map((entry) => (
                <div
                  key={entry.entry_id}
                  className="border border-sep-subtle bg-surface-2/40 rounded-xs p-3"
                >
                  <Row justify="between" wrap className="mb-2 border-b border-sep-subtle pb-1.5">
                    <Caption mono>
                      T{entry.tick} · obs={entry.observation_id} · req={entry.request_id}
                    </Caption>
                    <Caption mono>
                      {entry.char_count} chars ·{" "}
                      {entry.measured_journal_tokens !== null &&
                      entry.measured_journal_tokens !== undefined
                        ? `${entry.measured_journal_tokens} tok (backend_reported)`
                        : `~${entry.estimated_journal_tokens} tok (${entry.token_measurement_source})`}
                    </Caption>
                  </Row>
                  <Text size="base" as="p" className="whitespace-pre-wrap leading-relaxed text-ink">
                    {entry.entry_text}
                  </Text>
                </div>
              ))}
            </Stack>
          )}
        </Stack>
      </Panel>
    </Stack>
  );
}
