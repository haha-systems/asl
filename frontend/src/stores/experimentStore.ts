import { useSyncExternalStore } from "react";
import { aslApi } from "@/services/api";
import { ExperimentSocketClient, type WsConnectionState } from "@/services/ws";
import { streamingStore } from "@/stores/streamingStore";
import { workspaceStore } from "@/stores/workspaceStore";
import type {
  BackendConfigPayload,
  BackendTestResponse,
  CreateExperimentRequest,
  ExperimentEvent,
  ExperimentManifest,
  ExperimentSummary,
  InterventionRequest,
  PromptBundleDescriptor,
  RecordedPlayback,
  ReferenceExperimentDescriptor,
  ScenarioDescriptor,
  SpacecraftStateSnapshot,
} from "@/types/api";

export interface TelemetryHistoryPoint {
  tick: number;
  state: SpacecraftStateSnapshot;
}

export interface ExperimentStoreState {
  scenarios: ScenarioDescriptor[];
  referenceExperiments: ReferenceExperimentDescriptor[];
  prompts: PromptBundleDescriptor[];
  experiments: ExperimentManifest[];
  activeRunId: string | null;
  activeSummary: ExperimentSummary | null;
  events: ExperimentEvent[];
  telemetryHistory: TelemetryHistoryPoint[];
  playback: RecordedPlayback | null;
  wsStatus: WsConnectionState;
  backendConfig: BackendConfigPayload;
  backendTestResult: BackendTestResponse | null;
  busyAction: string | null;
  error: string | null;
}

const DEFAULT_BACKEND: BackendConfigPayload = {
  backend_type: "scripted",
  provider: "generic",
  base_url: "http://127.0.0.1:8080/v1",
  model_id: "",
  api_key: null,
  timeout_s: 60,
  scripted_experiment_id: "exp_a_nominal",
  scripted_chunk_delay_s: 0.01,
  native_structured_output: false,
};

let state: ExperimentStoreState = {
  scenarios: [],
  referenceExperiments: [],
  prompts: [],
  experiments: [],
  activeRunId: null,
  activeSummary: null,
  events: [],
  telemetryHistory: [],
  playback: null,
  wsStatus: "closed",
  backendConfig: DEFAULT_BACKEND,
  backendTestResult: null,
  busyAction: null,
  error: null,
};

const listeners = new Set<() => void>();
let socketClient: ExperimentSocketClient | null = null;
let refreshInFlight = false;
let lastSeenSequence = -1;

function maxSequenceOf(events: readonly ExperimentEvent[]): number {
  let maxSeq = -1;
  for (const ev of events) {
    if (ev.sequence_number > maxSeq) {
      maxSeq = ev.sequence_number;
    }
  }
  return maxSeq;
}

function emit(): void {
  for (const listener of listeners) {
    listener();
  }
}

function setState(patch: Partial<ExperimentStoreState>): void {
  state = { ...state, ...patch };
  emit();
}

function extractHistoryFromEvents(events: readonly ExperimentEvent[]): TelemetryHistoryPoint[] {
  const byTick = new Map<number, SpacecraftStateSnapshot>();
  for (const ev of events) {
    if (ev.event_type === "simulation_state_updated") {
      const snap = ev.payload as unknown as SpacecraftStateSnapshot;
      if (snap && typeof snap.tick === "number") {
        byTick.set(snap.tick, snap);
      }
    }
  }
  return Array.from(byTick.entries())
    .sort((a, b) => a[0] - b[0])
    .map(([tick, snap]) => ({ tick, state: snap }));
}

function mergeEvents(existing: readonly ExperimentEvent[], incoming: readonly ExperimentEvent[]): ExperimentEvent[] {
  if (incoming.length === 0) return existing as ExperimentEvent[];
  const bySeq = new Map<number, ExperimentEvent>();
  for (const ev of existing) bySeq.set(ev.sequence_number, ev);
  for (const ev of incoming) bySeq.set(ev.sequence_number, ev);
  return Array.from(bySeq.values()).sort((a, b) => a.sequence_number - b.sequence_number);
}

function disconnectSocket(): void {
  if (socketClient) {
    socketClient.disconnect();
    socketClient = null;
  }
}

async function refreshSummaryForActive(runId: string): Promise<void> {
  if (refreshInFlight || state.activeRunId !== runId) {
    return;
  }
  refreshInFlight = true;
  try {
    const summary = await aslApi.getExperiment(runId);
    if (state.activeRunId === runId) {
      setState({ activeSummary: summary });
    }
  } catch {
    // Non-fatal background refresh error.
  } finally {
    refreshInFlight = false;
  }
}

function handleIncomingEvent(runId: string, event: ExperimentEvent): void {
  if (state.activeRunId !== runId) {
    return;
  }
  if (event.sequence_number > lastSeenSequence) {
    lastSeenSequence = event.sequence_number;
  }
  if (event.event_type === "inference_chunk") {
    streamingStore.onChunk(event.payload);
    return;
  }
  if (event.event_type === "inference_requested") {
    streamingStore.onInferenceRequested(event.payload, event.tick);
  } else if (event.event_type === "inference_completed") {
    streamingStore.onCompleted(event.payload);
  } else if (event.event_type === "inference_failed") {
    streamingStore.onFailed(event.payload);
  }

  const nextEvents = mergeEvents(state.events, [event]);
  let nextHistory = state.telemetryHistory;
  if (event.event_type === "simulation_state_updated") {
    const snap = event.payload as unknown as SpacecraftStateSnapshot;
    if (snap && typeof snap.tick === "number") {
      const existingIdx = nextHistory.findIndex((pt) => pt.tick === snap.tick);
      if (existingIdx >= 0) {
        nextHistory = nextHistory.map((pt, i) => (i === existingIdx ? { tick: snap.tick, state: snap } : pt));
      } else {
        nextHistory = [...nextHistory, { tick: snap.tick, state: snap }].sort((a, b) => a.tick - b.tick);
      }
    }
  }

  setState({ events: nextEvents, telemetryHistory: nextHistory });

  if (
    event.event_type === "simulation_state_updated" ||
    event.event_type === "experiment_started" ||
    event.event_type === "experiment_paused" ||
    event.event_type === "experiment_resumed" ||
    event.event_type === "experiment_stopped" ||
    event.event_type === "experiment_completed" ||
    event.event_type === "experiment_failed" ||
    event.event_type === "experiment_budget_exhausted" ||
    event.event_type === "prediction_evaluated" ||
    event.event_type === "participant_journal_entry" ||
    event.event_type === "checkpoint_created" ||
    event.event_type === "researcher_intervention"
  ) {
    void refreshSummaryForActive(runId);
  }
}

function attachSocket(runId: string): void {
  disconnectSocket();
  socketClient = new ExperimentSocketClient(runId, {
    getLastSequence: () => lastSeenSequence,
    onStatusChange: (wsStatus) => setState({ wsStatus }),
    onEvent: (ev) => handleIncomingEvent(runId, ev),
  });
  socketClient.connect();
}

export const experimentStore = {
  subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },

  getSnapshot(): ExperimentStoreState {
    return state;
  },

  clearError(): void {
    setState({ error: null });
  },

  setBackendConfig(backendConfig: BackendConfigPayload): void {
    setState({ backendConfig });
  },

  async initialize(): Promise<void> {
    try {
      const [scenarios, referenceExperiments, prompts, experiments] = await Promise.all([
        aslApi.listScenarios(),
        aslApi.listReferenceExperiments(),
        aslApi.listPrompts(),
        aslApi.listExperiments(),
      ]);
      setState({ scenarios, referenceExperiments, prompts, experiments, error: null });
      const active = experiments.find((exp) => exp.is_active) ?? experiments[0];
      if (active && !state.activeRunId) {
        await this.selectExperiment(active.run_id);
      }
    } catch (err) {
      setState({ error: err instanceof Error ? err.message : String(err) });
    }
  },

  async refreshList(): Promise<void> {
    const experiments = await aslApi.listExperiments();
    setState({ experiments });
  },

  async testBackend(config: BackendConfigPayload): Promise<BackendTestResponse> {
    setState({ busyAction: "testBackend", error: null, backendConfig: config });
    try {
      const result = await aslApi.testBackend(config);
      setState({ backendTestResult: result, busyAction: null });
      return result;
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      throw err;
    }
  },

  async selectExperiment(runId: string): Promise<void> {
    setState({ busyAction: "selectExperiment", error: null, playback: null });
    workspaceStore.exitPlayback();
    streamingStore.reset();
    try {
      const [summary, events] = await Promise.all([
        aslApi.getExperiment(runId),
        aslApi.getEvents(runId, -1),
      ]);
      lastSeenSequence = maxSequenceOf(events);
      const telemetryHistory = extractHistoryFromEvents(events);
      const lastCompleted = [...events]
        .reverse()
        .find((ev) => ev.event_type === "inference_completed");
      if (lastCompleted) {
        streamingStore.onCompleted(lastCompleted.payload);
      }
      setState({
        activeRunId: runId,
        activeSummary: summary,
        events,
        telemetryHistory,
        busyAction: null,
      });
      if (summary.manifest.is_active) {
        attachSocket(runId);
      } else {
        disconnectSocket();
        setState({ wsStatus: "closed" });
      }
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      throw err;
    }
  },

  async createExperiment(req: CreateExperimentRequest): Promise<void> {
    setState({ busyAction: "createExperiment", error: null });
    streamingStore.reset();
    try {
      const summary = await aslApi.createExperiment(req);
      const runId = summary.manifest.run_id;
      const events = await aslApi.getEvents(runId, -1);
      lastSeenSequence = maxSequenceOf(events);
      await this.refreshList();
      setState({
        activeRunId: runId,
        activeSummary: summary,
        events,
        telemetryHistory: extractHistoryFromEvents(events),
        playback: null,
        busyAction: null,
      });
      workspaceStore.exitPlayback();
      attachSocket(runId);
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      throw err;
    }
  },

  async start(): Promise<void> {
    if (!state.activeRunId) return;
    const runId = state.activeRunId;
    setState({ busyAction: "start", error: null });
    try {
      await aslApi.startExperiment(runId);
      await refreshSummaryForActive(runId);
      setState({ busyAction: null });
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      throw err;
    }
  },

  async pause(): Promise<void> {
    if (!state.activeRunId) return;
    const runId = state.activeRunId;
    setState({ busyAction: "pause", error: null });
    try {
      await aslApi.pauseExperiment(runId);
      await refreshSummaryForActive(runId);
      setState({ busyAction: null });
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      throw err;
    }
  },

  async resume(): Promise<void> {
    if (!state.activeRunId) return;
    const runId = state.activeRunId;
    setState({ busyAction: "resume", error: null });
    try {
      await aslApi.resumeExperiment(runId);
      await refreshSummaryForActive(runId);
      setState({ busyAction: null });
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      throw err;
    }
  },

  async stop(): Promise<void> {
    if (!state.activeRunId) return;
    const runId = state.activeRunId;
    setState({ busyAction: "stop", error: null });
    try {
      await aslApi.stopExperiment(runId);
      await refreshSummaryForActive(runId);
      setState({ busyAction: null });
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      throw err;
    }
  },

  async step(): Promise<void> {
    if (!state.activeRunId) return;
    const runId = state.activeRunId;
    setState({ busyAction: "step", error: null });
    try {
      const summary = await aslApi.stepExperiment(runId);
      const newEvents = await aslApi.getEvents(runId, lastSeenSequence);
      const events = mergeEvents(state.events, newEvents);
      lastSeenSequence = Math.max(lastSeenSequence, maxSequenceOf(events));
      setState({
        activeSummary: summary,
        events,
        telemetryHistory: extractHistoryFromEvents(events),
        busyAction: null,
      });
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      throw err;
    }
  },

  async reset(seed?: number): Promise<void> {
    if (!state.activeRunId) return;
    setState({ busyAction: "reset", error: null });
    streamingStore.reset();
    try {
      const summary = await aslApi.resetExperiment(state.activeRunId, seed);
      const runId = summary.manifest.run_id;
      const events = await aslApi.getEvents(runId, -1);
      lastSeenSequence = maxSequenceOf(events);
      await this.refreshList();
      setState({
        activeRunId: runId,
        activeSummary: summary,
        events,
        telemetryHistory: extractHistoryFromEvents(events),
        playback: null,
        busyAction: null,
      });
      attachSocket(runId);
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      throw err;
    }
  },

  async injectIntervention(req: InterventionRequest): Promise<void> {
    if (!state.activeRunId) return;
    const runId = state.activeRunId;
    setState({ busyAction: "intervention", error: null });
    try {
      await aslApi.injectIntervention(runId, req);
      const newEvents = await aslApi.getEvents(runId, lastSeenSequence);
      const events = mergeEvents(state.events, newEvents);
      lastSeenSequence = Math.max(lastSeenSequence, maxSequenceOf(events));
      const summary = await aslApi.getExperiment(runId);
      setState({
        activeSummary: summary,
        events,
        telemetryHistory: extractHistoryFromEvents(events),
        busyAction: null,
      });
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      throw err;
    }
  },

  async createCheckpoint(label: string): Promise<void> {
    if (!state.activeRunId) return;
    const runId = state.activeRunId;
    setState({ busyAction: "checkpoint", error: null });
    try {
      await aslApi.createCheckpoint(runId, label);
      await refreshSummaryForActive(runId);
      setState({ busyAction: null });
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      throw err;
    }
  },

  async branch(payload: {
    checkpoint_id: string;
    branch_id: string;
    evaluation_phase: boolean;
    disable_context_writes: boolean;
  }): Promise<void> {
    if (!state.activeRunId) return;
    setState({ busyAction: "branch", error: null });
    streamingStore.reset();
    try {
      const summary = await aslApi.branchExperiment(state.activeRunId, payload);
      const runId = summary.manifest.run_id;
      const events = await aslApi.getEvents(runId, -1);
      lastSeenSequence = maxSequenceOf(events);
      await this.refreshList();
      setState({
        activeRunId: runId,
        activeSummary: summary,
        events,
        telemetryHistory: extractHistoryFromEvents(events),
        playback: null,
        busyAction: null,
      });
      attachSocket(runId);
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      throw err;
    }
  },

  async loadPlayback(runId: string, jumpToSeq?: number): Promise<void> {
    setState({ busyAction: "playback", error: null });
    try {
      const playback = await aslApi.getPlayback(runId);
      let idx = 0;
      if (jumpToSeq !== undefined) {
        const found = playback.frames.findIndex((f) => f.sequence_number >= jumpToSeq);
        idx = found >= 0 ? found : Math.max(0, playback.frames.length - 1);
      }
      setState({ playback, busyAction: null });
      workspaceStore.enterPlayback(idx);
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      throw err;
    }
  },

  async exportRun(runId: string): Promise<{ manifestPath: string; eventsJsonl: string } | null> {
    setState({ busyAction: "export", error: null });
    try {
      const res = await aslApi.exportExperiment(runId);
      setState({ busyAction: null });
      return { manifestPath: res.manifest_path, eventsJsonl: res.events_jsonl };
    } catch (err) {
      setState({
        busyAction: null,
        error: err instanceof Error ? err.message : String(err),
      });
      return null;
    }
  },
};

export function useExperimentState(): ExperimentStoreState {
  return useSyncExternalStore(experimentStore.subscribe, experimentStore.getSnapshot);
}
