import { useSyncExternalStore } from "react";

export interface ActiveInferenceState {
  activeRequestId: string | null;
  tick: number | null;
  startedAtMs: number | null;
  firstTokenAtMs: number | null;
  ttftMs: number | null;
  chunkCount: number;
  streamedText: string;
  streamedReasoning: string;
  lastLatencyMs: number | null;
  lastOutputTokens: number | null;
  lastInputTokens: number | null;
  lastReasoningTokens: number | null;
  lastAnswerTokens: number | null;
  lastCachedInputTokens: number | null;
  lastUsageSource: string | null;
  lastContextChars: number | null;
  lastError: string | null;
  lastSource: string | null;
}

const INITIAL_STATE: ActiveInferenceState = {
  activeRequestId: null,
  tick: null,
  startedAtMs: null,
  firstTokenAtMs: null,
  ttftMs: null,
  chunkCount: 0,
  streamedText: "",
  streamedReasoning: "",
  lastLatencyMs: null,
  lastOutputTokens: null,
  lastInputTokens: null,
  lastReasoningTokens: null,
  lastAnswerTokens: null,
  lastCachedInputTokens: null,
  lastUsageSource: null,
  lastContextChars: null,
  lastError: null,
  lastSource: null,
};

let state: ActiveInferenceState = { ...INITIAL_STATE };
const listeners = new Set<() => void>();

function notify(): void {
  for (const listener of listeners) {
    listener();
  }
}

/** Isolated high-frequency store for streamed model tokens so spacecraft views do not re-render per chunk. */
export const streamingStore = {
  subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },

  getSnapshot(): ActiveInferenceState {
    return state;
  },

  reset(): void {
    state = { ...INITIAL_STATE };
    notify();
  },

  onInferenceRequested(payload: Record<string, unknown>, tick: number | null): void {
    const requestId = typeof payload.request_id === "string" ? payload.request_id : null;
    const contextChars = typeof payload.context_chars === "number" ? payload.context_chars : null;
    state = {
      ...state,
      activeRequestId: requestId,
      tick,
      startedAtMs: performance.now(),
      firstTokenAtMs: null,
      ttftMs: null,
      chunkCount: 0,
      streamedText: "",
      streamedReasoning: "",
      lastContextChars: contextChars,
      lastError: null,
    };
    notify();
  },

  onChunk(payload: Record<string, unknown>): void {
    const deltaText = typeof payload.delta_text === "string" ? payload.delta_text : "";
    const deltaReasoning =
      typeof payload.delta_reasoning === "string" ? payload.delta_reasoning : "";
    const now = performance.now();
    const firstTokenAtMs = state.firstTokenAtMs ?? now;
    const ttftMs =
      state.ttftMs ?? (state.startedAtMs !== null ? Math.round(firstTokenAtMs - state.startedAtMs) : null);

    state = {
      ...state,
      firstTokenAtMs,
      ttftMs,
      chunkCount: state.chunkCount + 1,
      streamedText: state.streamedText + deltaText,
      streamedReasoning: state.streamedReasoning + deltaReasoning,
    };
    notify();
  },

  onCompleted(payload: Record<string, unknown>): void {
    const usage = (payload.usage as Record<string, unknown> | undefined) ?? {};
    const metrics = (payload.metrics as Record<string, unknown> | undefined) ?? {};
    const latency =
      typeof metrics.total_latency_ms === "number"
        ? metrics.total_latency_ms
        : typeof payload.latency_ms === "number"
          ? payload.latency_ms
          : null;
    const rawText = typeof payload.raw_text === "string" ? payload.raw_text : state.streamedText;
    const reasoningText =
      typeof payload.reasoning_text === "string" ? payload.reasoning_text : state.streamedReasoning;
    state = {
      ...state,
      activeRequestId: null,
      streamedText: rawText,
      streamedReasoning: reasoningText,
      lastLatencyMs: latency,
      lastOutputTokens: typeof usage.output_tokens === "number" ? usage.output_tokens : null,
      lastInputTokens: typeof usage.input_tokens === "number" ? usage.input_tokens : null,
      lastReasoningTokens:
        typeof usage.reasoning_tokens === "number" ? usage.reasoning_tokens : null,
      lastAnswerTokens: typeof usage.answer_tokens === "number" ? usage.answer_tokens : null,
      lastCachedInputTokens:
        typeof usage.cached_input_tokens === "number" ? usage.cached_input_tokens : null,
      lastUsageSource: typeof usage.source === "string" ? usage.source : null,
      lastSource:
        typeof metrics.measurement_source === "string"
          ? metrics.measurement_source
          : typeof payload.latency_source === "string"
            ? payload.latency_source
            : "client_measured",
      lastError: null,
    };
    notify();
  },

  onFailed(payload: Record<string, unknown>): void {
    const msg = typeof payload.error === "string" ? payload.error : "Inference failed";
    state = {
      ...state,
      activeRequestId: null,
      lastError: msg,
    };
    notify();
  },
};

export function useStreamingState(): ActiveInferenceState {
  return useSyncExternalStore(streamingStore.subscribe, streamingStore.getSnapshot);
}
