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
import type {
  BackendTestResponse,
  BudgetUsage,
  ContextIntegritySummary,
  ExperimentEvent,
  ExperimentManifest,
} from "@/types/api";

export interface InferenceMonitorProps {
  manifest: ExperimentManifest | null;
  budgetUsage: BudgetUsage | null;
  wsStatus: WsConnectionState;
  backendTestResult: BackendTestResponse | null;
  events: readonly ExperimentEvent[];
  contextIntegrity?: ContextIntegritySummary | null;
}

/** Displays inference backend telemetry, context integrity checks, and failure logs. */
export function InferenceMonitor({
  manifest,
  budgetUsage,
  wsStatus,
  backendTestResult,
  events,
  contextIntegrity,
}: InferenceMonitorProps) {
  const streaming = useStreamingState();

  const failures = events.filter(
    (e) =>
      e.event_type === "inference_failed" ||
      e.event_type === "participant_parse_failed" ||
      e.event_type === "context_integrity_warning",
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

        <Panel title="Context Integrity & Token Accounting">
          {contextIntegrity?.latest ? (
            <Stack gap="2">
              <div className="flex items-center justify-between">
                <StatusIndicator
                  compact
                  tone={
                    contextIntegrity.latest.status === "confirmed_truncation"
                      ? "fault"
                      : contextIntegrity.latest.status === "suspected_truncation"
                        ? "warning"
                        : "nominal"
                  }
                  label={contextIntegrity.latest.status.replace("_", " ")}
                />
                <Caption mono>
                  confirmed={contextIntegrity.confirmed_truncation_count ?? 0} · suspected=
                  {contextIntegrity.suspected_truncation_count ?? 0}
                </Caption>
              </div>
              <KeyValueList
                items={[
                  {
                    key: "msgs",
                    label: "Messages / Chars",
                    value: `${contextIntegrity.latest.submitted_message_count} msgs / ${contextIntegrity.latest.submitted_context_chars} chars`,
                    mono: true,
                  },
                  {
                    key: "tok",
                    label: "Est / Backend / Cached Tokens",
                    value: `${contextIntegrity.latest.estimated_input_tokens} / ${contextIntegrity.latest.backend_input_tokens ?? "—"} / ${contextIntegrity.latest.backend_cached_tokens ?? 0}`,
                    mono: true,
                  },
                  {
                    key: "cap",
                    label: "Capacity / Reserved Out",
                    value: `${contextIntegrity.latest.configured_context_capacity_tokens ?? "unbounded"} / ${contextIntegrity.latest.reserved_output_tokens}`,
                    mono: true,
                  },
                  {
                    key: "xforms",
                    label: "Context Transformations",
                    value:
                      contextIntegrity.latest.transformations.length > 0
                        ? contextIntegrity.latest.transformations.join(", ")
                        : "none",
                    mono: true,
                  },
                  {
                    key: "fb",
                    label: "Prediction Feedback Policy",
                    value: manifest?.prediction_feedback_policy ?? "disabled",
                    mono: true,
                  },
                ]}
              />
              {contextIntegrity.latest.warnings.length > 0 && (
                <ErrorState
                  title="Context Integrity Notice"
                  message={contextIntegrity.latest.warnings.join(" ")}
                />
              )}
            </Stack>
          ) : (
            <Stack gap="1">
              <Caption mono>
                Prediction feedback: {manifest?.prediction_feedback_policy ?? "disabled"} · strict_integrity:{" "}
                {String(Boolean(manifest?.strict_context_integrity))}
              </Caption>
              <Code block>{streaming.streamedText || "No completed context integrity checks yet."}</Code>
            </Stack>
          )}
        </Panel>
      </Grid>

      {streaming.streamedText && (
        <Panel title="Live Stream Buffer">
          <Code block>{streaming.streamedText}</Code>
        </Panel>
      )}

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
