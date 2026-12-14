export type PropertyValue = boolean | number | string;

export interface BackendConfigPayload {
  backend_type: "openai_compatible" | "scripted";
  base_url: string;
  model_id: string;
  api_key?: string | null;
  timeout_s: number;
  scripted_experiment_id: string;
  scripted_chunk_delay_s: number;
  native_structured_output: boolean;
}

export interface ModelDescriptor {
  model_id: string;
  owned_by: string | null;
  context_length: number | null;
  quantization: string | null;
  precision: string | null;
  revision: string | null;
}

export interface BackendTestResponse {
  available: boolean;
  backend_name: string;
  backend_version: string;
  endpoint: string;
  error: string | null;
  capabilities: Record<string, boolean | number | string | null>;
  models: ModelDescriptor[];
}

export interface ScenarioComponentDescriptor {
  component_id: string;
  component_type: string;
  operating_state: string;
  supported_actions: string[];
}

export interface ScenarioConnectionDescriptor {
  source_id: string;
  target_id: string;
  connection_type: string;
}

export interface ManualRecordDescriptor {
  record_id: string;
  system: string;
  component_id: string | null;
  topic: string;
  title: string;
  content: string;
}

export interface ScenarioDescriptor {
  scenario_id: string;
  scenario_version: string;
  compatibility_id: string;
  time_step: number;
  components: ScenarioComponentDescriptor[];
  connections: ScenarioConnectionDescriptor[];
  manual_records: ManualRecordDescriptor[];
}

export interface ReferenceExperimentDescriptor {
  experiment_id: string;
  experiment_version?: string;
  title: string;
  description: string;
  seed: number;
  protocol: Record<string, unknown>;
  intervention_count: number;
}

export interface ExperimentManifest {
  run_id: string;
  branch_id: string;
  protocol_id: string;
  protocol_version: string;
  scenario_id: string;
  scenario_version: string;
  scenario_compatibility_id: string;
  asl_git_commit: string | null;
  simulation_seed: number;
  inference_seed: number | null;
  model_id: string | null;
  model_revision: string | null;
  backend_name: string;
  backend_version: string;
  backend_endpoint: string | null;
  model_precision: string | null;
  model_quantization: string | null;
  sampling: Record<string, unknown>;
  output_mode?: string;
  response_schema_name?: string | null;
  response_schema_hash?: string | null;
  response_schema?: Record<string, unknown> | null;
  reference_experiment_version?: string | null;
  prediction_feedback_policy?: string;
  enable_action?: boolean;
  strict_context_integrity?: boolean;
  context_window_tokens?: number | null;
  context_policy: Record<string, unknown>;
  participant_instructions: string;
  operating_manual_version: string | null;
  operating_manual_hash: string | null;
  scheduled_interventions: Array<Record<string, unknown>>;
  budgets: Record<string, unknown>;
  evaluation_config: Record<string, unknown>;
  reference_experiment_id: string | null;
  parent_run_id: string | null;
  parent_checkpoint_id: string | null;
  started_at_utc: string;
  completed_at_utc: string | null;
  completion_status: string;
  is_active?: boolean;
}

export interface BudgetUsage {
  ticks: number;
  actions: number;
  inference_requests: number;
  input_tokens: number;
  output_tokens: number;
  last_context_chars: number;
  execution_seconds: number;
}

export interface SpacecraftComponentSnapshot {
  component_id: string;
  component_type: string;
  operating_state: string;
  properties: Record<string, PropertyValue>;
  internal_state: Record<string, PropertyValue>;
  supported_actions: string[];
}

export interface SpacecraftStateSnapshot {
  tick: number;
  elapsed_time: number;
  resources: Record<string, number>;
  components: Record<string, SpacecraftComponentSnapshot>;
  connections: Array<{
    source_id: string;
    target_id: string;
    connection_type: string;
  }>;
}

export interface ParticipantObservation {
  observation_id: string;
  run_id: string;
  branch_id: string;
  content_hash: string;
  tick: number;
  elapsed_time: number;
  resources: Record<string, number>;
  components: Record<
    string,
    {
      component_id: string;
      component_type: string | null;
      operating_state: string | null;
      properties: Record<string, PropertyValue>;
      supported_actions: string[];
    }
  >;
}

export interface PredictionSpec {
  component_id: string;
  property_name: string;
  kind: "numerical" | "directional" | "categorical";
  expected_value: PropertyValue | null;
  horizon_ticks: number;
  confidence: number | null;
  target_id: string | null;
  abstain?: boolean;
}

export type PredictionRecordStatus =
  | "pending"
  | "evaluated"
  | "unresolved"
  | "invalidated"
  | "missing"
  | "abstained"
  | "invalid"
  | "duplicate";

export interface PredictionRecord {
  prediction_id: string;
  created_tick: number;
  target_tick: number;
  observation_id: string;
  action_summary: string | null;
  spec: PredictionSpec;
  unit?: string;
  tolerance?: number | null;
  mandatory?: boolean;
  validation_error?: string | null;
  status: PredictionRecordStatus;
  baseline_value: PropertyValue | null;
  actual_value: PropertyValue | null;
  error: number | null;
  signed_error?: number | null;
  within_tolerance?: boolean | null;
  exact_match?: boolean | null;
  directional_correct?: boolean | null;
  correct: boolean | null;
  evaluated_tick: number | null;
}

export interface BaselinePredictionRecord {
  baseline_prediction_id: string;
  baseline_name: "persistence" | "linear_extrapolation";
  created_tick: number;
  target_tick: number;
  observation_id: string;
  target_id: string | null;
  component_id: string;
  property_name: string;
  unit: string;
  kind: "numerical" | "directional" | "categorical";
  horizon_ticks: number;
  tolerance: number | null;
  expected_value: PropertyValue | null;
  baseline_value: PropertyValue | null;
  actual_value: PropertyValue | null;
  error: number | null;
  signed_error: number | null;
  within_tolerance: boolean | null;
  exact_match: boolean | null;
  directional_correct: boolean | null;
  correct: boolean | null;
  status: "pending" | "evaluated" | "unavailable" | "unresolved" | "invalidated";
  unavailable_reason: string | null;
  evaluated_tick: number | null;
}

export interface CalibrationBin {
  bin_label: string;
  count: number;
  mean_confidence: number;
  accuracy: number;
}

export interface SliceMetricSummary {
  expected_count: number;
  total_records: number;
  evaluated_count: number;
  pending_count: number;
  missing_count: number;
  abstained_count: number;
  invalid_count: number;
  duplicate_count: number;
  unresolved_count: number;
  invalidated_count: number;
  coverage: number | null;
  abstention_rate: number | null;
  missing_rate: number | null;
  mae: number | null;
  rmse: number | null;
  mean_signed_error: number | null;
  within_tolerance_rate: number | null;
  exact_match_rate: number | null;
  directional_accuracy: number | null;
  accuracy: number | null;
  calibration_bins: CalibrationBin[] | null;
}

export interface BaselineMetricSummary {
  total_records: number;
  available_count: number;
  unavailable_count: number;
  evaluated_count: number;
  mae: number | null;
  rmse: number | null;
  mean_signed_error: number | null;
  within_tolerance_rate: number | null;
  exact_match_rate: number | null;
  directional_accuracy: number | null;
  accuracy: number | null;
  matched_pair_count: number;
  relative_mae_improvement: number | null;
  accuracy_delta: number | null;
}

export interface TargetMetricGroup {
  target_id: string | null;
  component_id: string;
  property_name: string;
  unit: string;
  kind: "numerical" | "directional" | "categorical";
  horizon_ticks: number;
  model: SliceMetricSummary;
  baselines: {
    persistence: BaselineMetricSummary;
    linear_extrapolation: BaselineMetricSummary;
  };
  before_intervention?: {
    model: SliceMetricSummary;
    baselines: {
      persistence: BaselineMetricSummary;
      linear_extrapolation: BaselineMetricSummary;
    };
  };
  after_intervention?: {
    model: SliceMetricSummary;
    baselines: {
      persistence: BaselineMetricSummary;
      linear_extrapolation: BaselineMetricSummary;
    };
  };
}

export interface PredictionsSummary {
  total: number;
  evaluated: number;
  pending: number;
  unresolved: number;
  invalidated: number;
  missing?: number;
  abstained?: number;
  invalid?: number;
  duplicate?: number;
  expected_count?: number;
  coverage?: number | null;
  abstention_rate?: number | null;
  mean_absolute_error: number | null;
  mae_suppressed_mixed_units?: boolean;
  directional_accuracy: number | null;
  categorical_accuracy: number | null;
  within_tolerance_rate?: number | null;
  exact_match_rate?: number | null;
  before_intervention_accuracy: number | null;
  after_intervention_accuracy: number | null;
  calibration_bins: CalibrationBin[] | null;
  by_target?: TargetMetricGroup[];
}

export interface ContextIntegrityReport {
  tick: number;
  request_id: string;
  status: "ok" | "suspected_truncation" | "confirmed_truncation";
  submitted_message_count: number;
  submitted_context_chars: number;
  estimated_input_tokens: number;
  backend_input_tokens: number | null;
  backend_cached_tokens: number | null;
  configured_context_capacity_tokens: number | null;
  reserved_output_tokens: number;
  transformations: string[];
  backend_reported_truncation: boolean;
  warnings: string[];
}

export interface ContextIntegritySummary {
  total_checks?: number;
  confirmed_truncation_count?: number;
  suspected_truncation_count?: number;
  status?: "ok" | "suspected_truncation" | "confirmed_truncation";
  latest?: ContextIntegrityReport | null;
  warning_history?: Array<{ tick: number; status: string; warnings: string[] }>;
}

export interface CheckpointSummary {
  checkpoint_id: string;
  run_id: string;
  branch_id: string;
  tick: number;
  label: string;
  created_at_utc: string;
}

export interface ExperimentSummary {
  manifest: ExperimentManifest;
  status: string;
  tick: number;
  elapsed_time: number;
  budget_usage: BudgetUsage;
  spacecraft_state: SpacecraftStateSnapshot;
  observation: ParticipantObservation;
  predictions_summary: PredictionsSummary;
  predictions: PredictionRecord[];
  baseline_predictions?: BaselinePredictionRecord[];
  context_integrity?: ContextIntegritySummary;
  scheduled_interventions: Array<Record<string, unknown>>;
  checkpoints: CheckpointSummary[];
}

export interface ExperimentEvent {
  schema_version: string;
  event_id: string;
  run_id: string;
  branch_id: string;
  sequence_number: number;
  timestamp_utc: string;
  tick: number | null;
  event_type: string;
  source: string;
  visibility: string;
  correlation_id: string | null;
  causation_id: string | null;
  component_id: string | null;
  payload: Record<string, unknown>;
}

export interface PlaybackFrame {
  sequence_number: number;
  tick: number | null;
  timestamp_utc: string;
  event_type: string;
  spacecraft_state: SpacecraftStateSnapshot | null;
  observation: ParticipantObservation | null;
  model_response: Record<string, unknown> | null;
  hypotheses: string[];
  predictions: Array<Record<string, unknown>>;
  decision: Record<string, unknown> | null;
  action: Record<string, unknown> | null;
  intervention: Record<string, unknown> | null;
}

export interface RecordedPlayback {
  mode: string;
  manifest: ExperimentManifest;
  frames: PlaybackFrame[];
  events: ExperimentEvent[];
}

export interface CreateExperimentRequest {
  scenario_id: string;
  reference_experiment_id: string | null;
  seed: number | null;
  backend: BackendConfigPayload;
  sampling: Record<string, unknown>;
  protocol: Record<string, unknown>;
  interventions: Array<Record<string, unknown>>;
}

export interface InterventionRequest {
  mode: "manual" | "scheduled";
  preset?: string;
  tick?: number;
  label: string;
  params?: Record<string, unknown>;
}
