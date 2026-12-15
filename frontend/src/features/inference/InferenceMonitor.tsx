import { DataTable } from "@/components/data/DataTable";
import { KeyValueList } from "@/components/data/KeyValueList";
import { Metric } from "@/components/data/Metric";
import { ProgressBar } from "@/components/data/ProgressBar";
import { StatusIndicator } from "@/components/data/StatusIndicator";
import { TimeSeriesChart, type TimeSeriesPoint } from "@/components/data/TimeSeriesChart";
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

function asNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function formatBudgetSummary(consumed: number, limit: number | null, unit: string): string {
  if (limit === null) {
    return `${consumed} ${unit} (unbounded)`;
  }
  const remaining = Math.max(0, limit - consumed);
  return `${consumed} / ${limit} ${unit} (${remaining} remaining)`;
}

/** Displays inference backend telemetry, reasoning vs answer tokens, and remaining budgets. */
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
  const lastMetrics = (lastCompleted?.payload.metrics as Record<string, unknown> | undefined) ?? {};

  const lastLatency =
    asNumber(lastMetrics.total_latency_ms) ??
    asNumber(lastCompleted?.payload.latency_ms) ??
    streaming.lastLatencyMs;
  const outputTokens = asNumber(lastUsage.output_tokens) ?? streaming.lastOutputTokens;
  const inputTokens = asNumber(lastUsage.input_tokens) ?? streaming.lastInputTokens;
  const lastReasoningTokens =
    asNumber(lastUsage.reasoning_tokens) ?? streaming.lastReasoningTokens;
  const lastAnswerTokens = asNumber(lastUsage.answer_tokens) ?? streaming.lastAnswerTokens;
  const usageSource =
    typeof lastUsage.source === "string"
      ? lastUsage.source
      : streaming.lastUsageSource ?? "unavailable";
  const usageReportedByBackend =
    usageSource === "backend_reported" || lastUsage.estimated === false;

  const genSpeed =
    outputTokens !== null && lastLatency !== null && lastLatency > 0
      ? outputTokens / (lastLatency / 1000)
      : null;

  const currentCtxChars = budgetUsage?.last_context_chars ?? streaming.lastContextChars ?? 0;
  const contextCapacityTokens =
    asNumber(contextIntegrity?.latest?.configured_context_capacity_tokens) ??
    asNumber(manifest?.context_window_tokens);
  const reservedOutputTokens =
    asNumber(contextIntegrity?.latest?.reserved_output_tokens) ??
    asNumber(manifest?.reasoning_config?.effective_completion_limit_tokens) ??
    asNumber(manifest?.sampling?.max_completion_tokens) ??
    asNumber(manifest?.sampling?.max_tokens) ??
    0;
  const observedInputTokens =
    asNumber(contextIntegrity?.latest?.backend_input_tokens) ?? inputTokens;
  const advisoryEstInputTokens = asNumber(contextIntegrity?.latest?.estimated_input_tokens);
  const tokenProgressValue =
    observedInputTokens !== null
      ? observedInputTokens + reservedOutputTokens
      : advisoryEstInputTokens !== null
        ? advisoryEstInputTokens + reservedOutputTokens
        : null;
  const tokenProgressLabel =
    observedInputTokens !== null
      ? "Context Window (backend tokens + reserved out)"
      : "Context Window (advisory est. tokens + reserved out)";

  const reasoningPoints: TimeSeriesPoint[] = [];
  const answerPoints: TimeSeriesPoint[] = [];
  const totalCompletionPoints: TimeSeriesPoint[] = [];
  for (const ev of completed) {
    const tick = ev.tick;
    if (tick === null) continue;
    const usage = (ev.payload.usage as Record<string, unknown> | undefined) ?? {};
    const rTok = asNumber(usage.reasoning_tokens);
    const aTok = asNumber(usage.answer_tokens);
    const oTok = asNumber(usage.output_tokens);
    if (rTok !== null) reasoningPoints.push({ x: tick, y: rTok });
    if (aTok !== null) answerPoints.push({ x: tick, y: aTok });
    if (oTok !== null) totalCompletionPoints.push({ x: tick, y: oTok });
  }

  const cumulativeReasoning =
    reasoningPoints.length > 0
      ? budgetUsage?.reasoning_tokens ?? reasoningPoints.reduce((acc, pt) => acc + pt.y, 0)
      : null;
  const cumulativeAnswer =
    answerPoints.length > 0
      ? budgetUsage?.answer_tokens ?? answerPoints.reduce((acc, pt) => acc + pt.y, 0)
      : null;

  const reasoningCfg = manifest?.reasoning_config ?? {};
  const effectiveReasoningMode =
    reasoningCfg.effective_reasoning_enabled === true
      ? "enabled"
      : reasoningCfg.effective_reasoning_enabled === false
        ? "disabled"
        : "default";
  const effectiveBudget = asNumber(reasoningCfg.effective_reasoning_budget_tokens);
  const effectiveEffort =
    typeof reasoningCfg.effective_reasoning_effort === "string"
      ? reasoningCfg.effective_reasoning_effort
      : null;
  const effectiveCompletionLimit = asNumber(reasoningCfg.effective_completion_limit_tokens);
  const answerHeadroom = asNumber(reasoningCfg.reserved_answer_headroom_tokens);

  const budgets = (manifest?.budgets ?? {}) as Record<string, unknown>;
  const maxTicks = asNumber(budgets.max_ticks);
  const maxRequests = asNumber(budgets.max_inference_requests);
  const maxInputTokens = asNumber(budgets.max_input_tokens);
  const maxOutputTokens = asNumber(budgets.max_output_tokens);
  const maxReasoningBudget = asNumber(budgets.max_reasoning_tokens);
  const maxTotalTokens = asNumber(budgets.max_total_tokens);

  return (
    <Stack gap="3">
      <Grid cols={4} gap="2">
        <Metric
          label="Active Backend / Provider"
          value={manifest?.backend_name ?? backendTestResult?.backend_name ?? "—"}
          subtext={`provider=${manifest?.backend_provider ?? String(backendTestResult?.capabilities?.provider_name ?? "generic")} · ${manifest?.model_id ?? "—"}`}
        />
        <Metric
          label="TTFT / Total Latency"
          value={lastLatency}
          precision={1}
          unit="ms"
          subtext={
            streaming.ttftMs !== null
              ? `TTFT ${streaming.ttftMs.toFixed(0)} ms (client clock)`
              : "Client clock measurement"
          }
        />
        <Metric
          label="Generation Speed"
          value={genSpeed}
          precision={1}
          unit="tok/s"
          subtext={usageReportedByBackend ? "Backend tokens / client clock" : "Usage unavailable"}
        />
        <Metric
          label="Tokens (In / Completion Total)"
          value={
            budgetUsage
              ? `${budgetUsage.input_tokens} / ${budgetUsage.output_tokens}`
              : inputTokens !== null
                ? `${inputTokens} / ${outputTokens ?? 0}`
                : null
          }
          subtext={usageReportedByBackend ? "Completion includes reasoning" : "Source unavailable"}
        />
      </Grid>

      <Grid cols={3} gap="2">
        <Metric
          label="Reasoning Tokens (Total)"
          value={cumulativeReasoning}
          precision={0}
          unit="tok"
          subtext={
            lastReasoningTokens !== null
              ? `Last request: ${lastReasoningTokens} tok`
              : "Not reported by backend"
          }
        />
        <Metric
          label="Answer Tokens (Total)"
          value={cumulativeAnswer}
          precision={0}
          unit="tok"
          subtext={
            lastAnswerTokens !== null
              ? `Last request: ${lastAnswerTokens} tok`
              : "Not reported separately"
          }
        />
        <Metric
          label="Reasoning Controls"
          value={`${effectiveReasoningMode}${effectiveBudget !== null ? ` · ${effectiveBudget} tok` : effectiveEffort ? ` · ${effectiveEffort}` : ""}`}
          subtext={
            effectiveCompletionLimit !== null
              ? `Completion cap: ${effectiveCompletionLimit}${answerHeadroom !== null ? ` (headroom ${answerHeadroom})` : ""}`
              : "Default completion cap"
          }
        />
      </Grid>

      <Grid cols={2} gap="3">
        <Panel title="Reasoning Expenditure Across Ticks">
          <TimeSeriesChart
            title="Completion Token Breakdown per Tick"
            unit="tok"
            series={[
              {
                id: "reasoning_tokens",
                label: "Reasoning",
                points: reasoningPoints,
                tone: "warning",
              },
              {
                id: "answer_tokens",
                label: "Answer",
                points: answerPoints,
                tone: "nominal",
              },
              {
                id: "output_tokens",
                label: "Total Completion",
                points: totalCompletionPoints,
                tone: "secondary",
                dashed: true,
              },
            ]}
          />
        </Panel>

        <Panel title="Remaining Experiment Budget">
          <Stack gap="2">
            {maxTicks !== null && (
              <ProgressBar
                label={`Simulation Ticks (${formatBudgetSummary(budgetUsage?.ticks ?? 0, maxTicks, "ticks")})`}
                value={budgetUsage?.ticks ?? 0}
                max={maxTicks}
                tone={(budgetUsage?.ticks ?? 0) >= maxTicks ? "warning" : "default"}
              />
            )}
            {maxRequests !== null && (
              <ProgressBar
                label={`Inference Requests (${formatBudgetSummary(budgetUsage?.inference_requests ?? 0, maxRequests, "reqs")})`}
                value={budgetUsage?.inference_requests ?? 0}
                max={maxRequests}
                tone={(budgetUsage?.inference_requests ?? 0) >= maxRequests ? "warning" : "default"}
              />
            )}
            {maxReasoningBudget !== null && (
              <ProgressBar
                label={`Reasoning Token Budget (${formatBudgetSummary(budgetUsage?.reasoning_tokens ?? 0, maxReasoningBudget, "tok")})`}
                value={budgetUsage?.reasoning_tokens ?? 0}
                max={maxReasoningBudget}
                tone={
                  (budgetUsage?.reasoning_tokens ?? 0) >= maxReasoningBudget * 0.85
                    ? "warning"
                    : "default"
                }
              />
            )}
            {maxOutputTokens !== null && (
              <ProgressBar
                label={`Completion Token Budget (${formatBudgetSummary(budgetUsage?.output_tokens ?? 0, maxOutputTokens, "tok")})`}
                value={budgetUsage?.output_tokens ?? 0}
                max={maxOutputTokens}
                tone={
                  (budgetUsage?.output_tokens ?? 0) >= maxOutputTokens * 0.85
                    ? "warning"
                    : "default"
                }
              />
            )}
            <KeyValueList
              items={[
                {
                  key: "rem_ticks",
                  label: "Ticks Budget",
                  value: formatBudgetSummary(budgetUsage?.ticks ?? 0, maxTicks, "ticks"),
                  mono: true,
                },
                {
                  key: "rem_reqs",
                  label: "Inference Requests",
                  value: formatBudgetSummary(
                    budgetUsage?.inference_requests ?? 0,
                    maxRequests,
                    "reqs",
                  ),
                  mono: true,
                },
                {
                  key: "rem_reason",
                  label: "Reasoning Tokens",
                  value: formatBudgetSummary(
                    budgetUsage?.reasoning_tokens ?? 0,
                    maxReasoningBudget,
                    "tok",
                  ),
                  mono: true,
                },
                {
                  key: "rem_out",
                  label: "Completion Tokens",
                  value: formatBudgetSummary(
                    budgetUsage?.output_tokens ?? 0,
                    maxOutputTokens,
                    "tok",
                  ),
                  mono: true,
                },
                {
                  key: "rem_in",
                  label: "Input Tokens",
                  value: formatBudgetSummary(budgetUsage?.input_tokens ?? 0, maxInputTokens, "tok"),
                  mono: true,
                },
                {
                  key: "rem_tot",
                  label: "Total Tokens",
                  value: formatBudgetSummary(budgetUsage?.total_tokens ?? 0, maxTotalTokens, "tok"),
                  mono: true,
                },
              ]}
            />
          </Stack>
        </Panel>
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
            {contextCapacityTokens !== null && tokenProgressValue !== null ? (
              <ProgressBar
                label={tokenProgressLabel}
                value={tokenProgressValue}
                max={contextCapacityTokens}
                tone={tokenProgressValue >= contextCapacityTokens ? "fault" : tokenProgressValue > contextCapacityTokens * 0.85 ? "warning" : "default"}
              />
            ) : contextCapacityTokens !== null ? (
              <Caption mono>
                Configured context window: {contextCapacityTokens} tok (reserved out:{" "}
                {reservedOutputTokens} tok)
              </Caption>
            ) : (
              <Caption mono>
                Context window capacity: unknown (enforced by inference backend)
              </Caption>
            )}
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
                  key: "diag_chars",
                  label: "Last Context Size (diagnostic chars)",
                  value: currentCtxChars,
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
                  label: "Last Request (In / Reason / Ans / Total Out)",
                  value:
                    inputTokens !== null || outputTokens !== null
                      ? `${inputTokens ?? "—"} / ${lastReasoningTokens ?? "—"} / ${lastAnswerTokens ?? "—"} / ${outputTokens ?? "—"} (${usageSource})`
                      : "—",
                  mono: true,
                },
                ...((budgetUsage?.journal_entries ?? 0) > 0
                  ? [
                      {
                        key: "journal_tok",
                        label: "Journal Tokens (Client Estimate)",
                        value: `~${budgetUsage?.estimated_journal_tokens ?? 0} tok (${budgetUsage?.journal_entries ?? 0} entries, ${budgetUsage?.journal_chars ?? 0} chars)`,
                        mono: true,
                      },
                    ]
                  : []),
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
              header: "Failure / Exhaustion",
              width: "w-56",
              render: (r) => (
                <StatusIndicator
                  compact
                  tone="fault"
                  label={
                    r.payload.exhaustion_kind && r.payload.exhaustion_kind !== "none"
                      ? `${String(r.payload.exhaustion_kind)}`
                      : r.payload.failure_kind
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
