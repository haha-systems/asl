import { DataTable } from "@/components/data/DataTable";
import { KeyValueList } from "@/components/data/KeyValueList";
import { Metric } from "@/components/data/Metric";
import { ProgressBar } from "@/components/data/ProgressBar";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { ErrorState } from "@/components/feedback/ErrorState";
import { Grid } from "@/components/layout/Grid";
import { Panel } from "@/components/layout/Panel";
import { Stack } from "@/components/layout/Stack";
import { Caption } from "@/components/typography/Caption";
import { Code } from "@/components/typography/Code";
import type { WsConnectionState } from "@/services/ws";
import { useStreamingState } from "@/stores/streamingStore";
import type { BackendTestResponse, BudgetUsage, ExperimentEvent, ExperimentManifest } from "@/types/api";

export interface InferenceMonitorProps {
  manifest: ExperimentManifest | null;
  budgetUsage: BudgetUsage | null;
  wsStatus: WsConnectionState;
  backendTestResult: BackendTestResponse | null;
  events: readonly ExperimentEvent[];
}

/** Displays inference backend telemetry, separating backend-reported vs client-measured metrics. */
export function InferenceMonitor({
  manifest,
  budgetUsage,
  wsStatus,
  backendTestResult,
  events,
}: InferenceMonitorProps) {
  const streaming = useStreamingState();

  const failures = events.filter(
    (e) => e.event_type === "inference_failed" || e.event_type === "participant_parse_failed",
  );
  const completed = events.filter((e) => e.event_type === "inference_completed");
  const lastCompleted = completed[completed.length - 1];
  const lastUsage = (lastCompleted?.payload.usage as Record<string, unknown> | undefined) ?? {};
  const lastLatency =
    typeof lastCompleted?.payload.latency_ms === "number"
      ? lastCompleted.payload.latency_ms
      : streaming.lastLatencyMs;
  const outputTokens =
    typeof lastUsage.output_tokens === "number"
      ? lastUsage.output_tokens
      : streaming.lastOutputTokens;
  const inputTokens =
    typeof lastUsage.input_tokens === "number"
      ? lastUsage.input_tokens
      : streaming.lastInputTokens;
  const usageReportedByBackend = lastUsage.estimated === false;

  const genSpeed =
    outputTokens !== null && lastLatency !== null && lastLatency > 0
      ? outputTokens / (lastLatency / 1000)
      : null;

  const maxCtxChars = Number((manifest?.context_policy?.max_chars as number | undefined) ?? 64000);
  const currentCtxChars = budgetUsage?.last_context_chars ?? streaming.lastContextChars ?? 0;

  return (
    <Stack gap="3">
      <Grid cols={6} gap="2">
        <Metric
          label="Active Backend"
          value={manifest?.backend_name ?? backendTestResult?.backend_name ?? "—"}
          subtext={manifest?.backend_endpoint ?? backendTestResult?.endpoint ?? "No endpoint"}
        />
        <Metric
          label="Model Identifier"
          value={manifest?.model_id ?? "—"}
          subtext={manifest?.model_quantization ?? "Quantization unknown"}
        />
        <Metric
          label="TTFT (Client Measured)"
          value={streaming.ttftMs}
          precision={0}
          unit="ms"
          subtext={streaming.ttftMs === null ? "No stream measurement" : "Client clock delta"}
        />
        <Metric
          label="Latency (Client Measured)"
          value={lastLatency}
          precision={1}
          unit="ms"
          subtext={lastCompleted ? "Total request duration" : "No completed request"}
        />
        <Metric
          label="Generation Speed"
          value={genSpeed}
          precision={1}
          unit="tok/s"
          subtext={usageReportedByBackend ? "Backend tokens / client clock" : "Estimated tokens / client clock"}
        />
        <Metric
          label="Tokens (In / Out Total)"
          value={
            budgetUsage
              ? `${budgetUsage.input_tokens} / ${budgetUsage.output_tokens}`
              : inputTokens !== null
                ? `${inputTokens} / ${outputTokens ?? 0}`
                : null
          }
          subtext={usageReportedByBackend ? "Source: backend usage" : "Source: client/backend"}
        />
      </Grid>

      <Grid cols={2} gap="3">
        <Panel
          title="Connection & Active Request"
          actions={
            <StatusIndicator
              compact
              tone={
                wsStatus === "open"
                  ? "nominal"
                  : wsStatus === "reconnecting" || wsStatus === "connecting"
                    ? "warning"
                    : "offline"
              }
              label={`WS ${wsStatus}`}
            />
          }
        >
          <Stack gap="3">
            <ProgressBar
              label="Context Window Consumption (chars)"
              value={currentCtxChars}
              max={maxCtxChars}
              tone={currentCtxChars > maxCtxChars * 0.85 ? "warning" : "default"}
            />
            <KeyValueList
              items={[
                {
                  key: "req",
                  label: "Current Request",
                  value: streaming.activeRequestId ?? "idle",
                  mono: true,
                },
                {
                  key: "chunks",
                  label: "Streamed Chunks",
                  value: streaming.chunkCount,
                  mono: true,
                },
                {
                  key: "reqs",
                  label: "Total Inference Requests",
                  value: budgetUsage?.inference_requests ?? 0,
                  mono: true,
                },
                {
                  key: "out_mode",
                  label: "Output Mode",
                  value: manifest?.output_mode ?? "prompt_json",
                  mono: true,
                },
                {
                  key: "last_tok",
                  label: "Last Request Tokens (In / Out)",
                  value:
                    inputTokens !== null || outputTokens !== null
                      ? `${inputTokens ?? "—"} / ${outputTokens ?? "—"} (${usageReportedByBackend ? "backend-reported" : "client-estimated"})`
                      : "—",
                  mono: true,
                },
              ]}
            />
            {streaming.lastError && (
              <ErrorState title="Latest Inference Error" message={streaming.lastError} />
            )}
          </Stack>
        </Panel>

        <Panel title="Live Stream Buffer">
          {streaming.activeRequestId ? (
            <Stack gap="1">
              <Caption mono>
                Receiving chunks for request {streaming.activeRequestId} (tick {streaming.tick ?? "—"})
              </Caption>
              <Code block>{streaming.streamedText || "Waiting for first token..."}</Code>
            </Stack>
          ) : (
            <Code block>{streaming.streamedText || "No active inference stream."}</Code>
          )}
        </Panel>
      </Grid>

      <Panel title={`Request & Parse Failures (${failures.length})`} padding="none">
        <DataTable
          rows={failures.slice().reverse()}
          getRowKey={(r) => r.event_id}
          maxHeightClass="h-48"
          emptyMessage="No inference or schema validation failures recorded"
          columns={[
            {
              key: "seq",
              header: "Seq",
              width: "w-16",
              render: (r) => <span className="font-mono">#{r.sequence_number}</span>,
            },
            {
              key: "tick",
              header: "Tick",
              width: "w-14",
              render: (r) => <span className="font-mono">{r.tick ?? "—"}</span>,
            },
            {
              key: "type",
              header: "Failure Type",
              width: "w-48",
              render: (r) => (
                <StatusIndicator
                  compact
                  tone="fault"
                  label={
                    r.payload.failure_kind
                      ? `${r.event_type}:${String(r.payload.failure_kind)}`
                      : r.event_type
                  }
                />
              ),
            },
            {
              key: "err",
              header: "Diagnostic",
              render: (r) => (
                <span className="font-mono text-ink-secondary">
                  {String(r.payload.error ?? r.payload.reason ?? "Unknown error")}
                </span>
              ),
            },
          ]}
        />
      </Panel>
    </Stack>
  );
}
