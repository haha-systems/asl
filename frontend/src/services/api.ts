import type {
  BackendConfigPayload,
  BackendTestResponse,
  CheckpointSummary,
  CreateExperimentRequest,
  ExperimentEvent,
  ExperimentManifest,
  ExperimentSummary,
  InterventionRequest,
  JournalEntryRecord,
  ModelDescriptor,
  PromptBundleDescriptor,
  ProviderProfileDescriptor,
  RecordedPlayback,
  ReferenceExperimentDescriptor,
  ScenarioDescriptor,
} from "@/types/api";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) {
        detail = body.detail;
      }
    } catch {
      // Fall back to HTTP status string.
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export const aslApi = {
  health: () => requestJson<{ status: string }>("/api/health"),

  listScenarios: () =>
    requestJson<{ scenarios: ScenarioDescriptor[] }>("/api/scenarios").then(
      (r) => r.scenarios,
    ),

  listReferenceExperiments: () =>
    requestJson<{ experiments: ReferenceExperimentDescriptor[] }>(
      "/api/reference-experiments",
    ).then((r) => r.experiments),

  listProviders: () =>
    requestJson<{ providers: ProviderProfileDescriptor[] }>(
      "/api/backends/providers",
    ).then((r) => r.providers),

  listPrompts: () =>
    requestJson<{ prompts: PromptBundleDescriptor[] }>("/api/prompts").then(
      (r) => r.prompts,
    ),

  testBackend: (payload: BackendConfigPayload) =>
    requestJson<BackendTestResponse>("/api/backends/test", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listBackendModels: (payload: BackendConfigPayload) =>
    requestJson<{ models: ModelDescriptor[] }>("/api/backends/models", {
      method: "POST",
      body: JSON.stringify(payload),
    }).then((r) => r.models),

  listExperiments: () =>
    requestJson<{ experiments: ExperimentManifest[] }>("/api/experiments").then(
      (r) => r.experiments,
    ),

  createExperiment: (payload: CreateExperimentRequest) =>
    requestJson<ExperimentSummary>("/api/experiments", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getExperiment: (runId: string) =>
    requestJson<ExperimentSummary>(`/api/experiments/${encodeURIComponent(runId)}`),

  getEvents: (runId: string, afterSeq = -1, limit?: number) => {
    const params = new URLSearchParams({ after_seq: String(afterSeq) });
    if (limit !== undefined) {
      params.set("limit", String(limit));
    }
    return requestJson<{ events: ExperimentEvent[] }>(
      `/api/experiments/${encodeURIComponent(runId)}/events?${params.toString()}`,
    ).then((r) => r.events);
  },

  startExperiment: (runId: string) =>
    requestJson<{ run_id: string; status: string }>(
      `/api/experiments/${encodeURIComponent(runId)}/start`,
      { method: "POST" },
    ),

  pauseExperiment: (runId: string) =>
    requestJson<{ run_id: string; status: string }>(
      `/api/experiments/${encodeURIComponent(runId)}/pause`,
      { method: "POST" },
    ),

  resumeExperiment: (runId: string) =>
    requestJson<{ run_id: string; status: string }>(
      `/api/experiments/${encodeURIComponent(runId)}/resume`,
      { method: "POST" },
    ),

  stopExperiment: (runId: string) =>
    requestJson<{ run_id: string; status: string }>(
      `/api/experiments/${encodeURIComponent(runId)}/stop`,
      { method: "POST" },
    ),

  stepExperiment: (runId: string) =>
    requestJson<ExperimentSummary>(
      `/api/experiments/${encodeURIComponent(runId)}/step`,
      { method: "POST" },
    ),

  resetExperiment: (runId: string, seed?: number) =>
    requestJson<ExperimentSummary>(
      `/api/experiments/${encodeURIComponent(runId)}/reset`,
      {
        method: "POST",
        body: JSON.stringify(seed === undefined ? {} : { seed }),
      },
    ),

  injectIntervention: (runId: string, payload: InterventionRequest) =>
    requestJson<{ intervention_id: string; tick: number; mode: string }>(
      `/api/experiments/${encodeURIComponent(runId)}/interventions`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    ),

  createCheckpoint: (runId: string, label: string) =>
    requestJson<CheckpointSummary>(
      `/api/experiments/${encodeURIComponent(runId)}/checkpoints`,
      {
        method: "POST",
        body: JSON.stringify({ label }),
      },
    ),

  branchExperiment: (
    runId: string,
    payload: {
      checkpoint_id: string;
      branch_id: string;
      evaluation_phase: boolean;
      disable_context_writes: boolean;
    },
  ) =>
    requestJson<ExperimentSummary>(
      `/api/experiments/${encodeURIComponent(runId)}/branch`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    ),

  exportExperiment: (runId: string) =>
    requestJson<{
      run_id: string;
      manifest_path: string;
      events_path: string;
      manifest: ExperimentManifest;
      journal_entries?: JournalEntryRecord[];
      events_jsonl: string;
    }>(`/api/experiments/${encodeURIComponent(runId)}/export`),

  getPlayback: (runId: string) =>
    requestJson<RecordedPlayback>(
      `/api/experiments/${encodeURIComponent(runId)}/playback`,
    ),
};
