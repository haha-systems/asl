import { JSONViewer } from "@/components/data/JSONViewer";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { EmptyState } from "@/components/feedback/EmptyState";
import { Panel } from "@/components/layout/Panel";
import { Row } from "@/components/layout/Row";
import { Stack } from "@/components/layout/Stack";
import { Caption } from "@/components/typography/Caption";
import { Code } from "@/components/typography/Code";
import { Text } from "@/components/typography/Text";
import { useStreamingState } from "@/stores/streamingStore";

export interface ModelResponseViewerProps {
  completedPayload?: Record<string, unknown> | null;
  tick?: number | null;
  observationId?: string | null;
}

/** Renders live streamed chunks or selected completed model response with strict rationale labeling. */
export function ModelResponseViewer({
  completedPayload,
  tick,
  observationId,
}: ModelResponseViewerProps) {
  const streaming = useStreamingState();
  const isLiveStreaming = streaming.activeRequestId !== null;

  const rawText = isLiveStreaming
    ? streaming.streamedText
    : typeof completedPayload?.raw_text === "string"
      ? completedPayload.raw_text
      : streaming.streamedText;

  const reasoningText = isLiveStreaming
    ? streaming.streamedReasoning
    : typeof completedPayload?.reasoning_text === "string"
      ? completedPayload.reasoning_text
      : streaming.streamedReasoning;

  const parsed =
    completedPayload?.parsed && typeof completedPayload.parsed === "object"
      ? (completedPayload.parsed as Record<string, unknown>)
      : null;

  const reportedRationale =
    parsed && typeof parsed.reported_rationale === "string" ? parsed.reported_rationale : null;

  const reportedUncertainty =
    parsed?.uncertainty !== undefined && parsed.uncertainty !== null
      ? String(parsed.uncertainty)
      : null;

  return (
    <Panel
      title="Model Response"
      subtitle={
        isLiveStreaming
          ? `Streaming req ${streaming.activeRequestId?.slice(0, 8)}`
          : tick !== undefined && tick !== null
            ? `Tick ${tick}${observationId ? ` · obs ${observationId.slice(0, 8)}` : ""}`
            : undefined
      }
      actions={
        isLiveStreaming ? (
          <StatusIndicator tone="active" label="STREAMING" compact />
        ) : completedPayload ? (
          <StatusIndicator tone="nominal" label="PARSED" compact />
        ) : null
      }
    >
      {!rawText && !isLiveStreaming ? (
        <EmptyState
          title="No Inference Output"
          description="Live streamed chunks and parsed model responses will appear here once an experiment runs."
        />
      ) : (
        <Stack gap="2">
          {reportedRationale && (
            <div className="border border-sep-subtle bg-surface-2 rounded-xs p-2">
              <Row justify="between" className="mb-1">
                <span className="text-xs font-medium text-ink">Reported Rationale</span>
                <Caption>Model-generated explanation (unverified)</Caption>
              </Row>
              <Text size="sm" tone="secondary" as="p">
                {reportedRationale}
              </Text>
              {reportedUncertainty !== null && (
                <Caption mono className="block mt-1">
                  Expressed uncertainty: {reportedUncertainty}
                </Caption>
              )}
            </div>
          )}

          {reasoningText && (
            <div className="border border-sep-subtle bg-surface-2/60 rounded-xs p-2">
              <Row justify="between" className="mb-1">
                <span className="text-xs font-medium text-ink">Backend Reasoning Field</span>
                <Caption>Backend-provided output (incomplete internal trace)</Caption>
              </Row>
              <Code block>{reasoningText}</Code>
            </div>
          )}

          <div>
            <Caption className="block mb-1">Raw Output</Caption>
            <Code block>{rawText}</Code>
          </div>

          {parsed && (
            <div>
              <Caption className="block mb-1">Parsed Structured Schema</Caption>
              <JSONViewer data={parsed} collapsed maxHeightClass="max-h-56" />
            </div>
          )}
        </Stack>
      )}
    </Panel>
  );
}
