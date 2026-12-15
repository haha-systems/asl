# ASL Platform Architecture

This document describes the architecture of the Arachne Spacecraft Laboratory (ASL) experiment runner, inference interface, event storage, and research console.

## 1. Five-Component Separation

ASL divides responsibilities across five independent components:

1. **Simulation engine (`src/asl/engine/`):** Owns authoritative spacecraft state, deterministic random generation, rules, scheduled interventions, checkpoints, and experience replay. It has zero dependencies on inference, HTTP networking, SQLite storage, or UI libraries.
2. **Inference interface (`src/asl/inference/`):** Defines the backend-independent `InferenceBackend` protocol and capability flags (`InferenceCapabilities`). Includes `OpenAICompatibleBackend` (HTTP `/models` and `/chat/completions` streaming and cancellation) and `ScriptedInferenceBackend` (deterministic test backend). Future native MLX and PyTorch backends will implement this same protocol to expose hidden states, residual streams, attention, and intervention hooks.
3. **Experiment runner (`src/asl/experiments/`):** Connects a participant (language model or scripted participant) strictly to public `SimulationEngine` observations and actions. Executes the configurable cognitive cycle, enforces strict JSON parsing (`parse_participant_response`) without silent repair, records pre-execution predictions (`PredictionTracker`), manages explicit context policies (`full`, `bounded`, `stateless`), enforces resource budgets, and handles pause/resume/step/stop/checkpoint/branch operations.
4. **Event recording and persistence (`src/asl/events/`):** Persists append-only `ExperimentEvent` envelopes, `ExperimentManifest` provenance records, and JSON-serialized `SimulationCheckpoint` snapshots into local SQLite (`ExperimentStore`). Supports JSONL + manifest exports and offline `ExperimentPlayback` without re-running inference. API credentials (`api_key`, `authorization`, `secret`, `password`, `bearer`) are recursively stripped before persistence.
5. **Web research console (`src/asl/server/` and `frontend/`):** FastAPI HTTP + WebSocket server and a monochrome, dual-theme React + TypeScript + Tailwind CSS research console built on a domain-agnostic design system and Storybook catalogue.

## 2. Information Isolation Guarantees

- **Participant vs. researcher visibility:** Model prompts include only `ParticipantInstructions`, scenario operating manual records (when enabled), and filtered `Observation` objects. Ground-truth fields (`internal_state`, hidden `fault_code` values, future `scheduled_interventions`, `GroundTruthInspector` snapshots, and researcher documentation) never enter participant prompts.
- **Learning vs. evaluation isolation:** Branching or creating a run in `evaluation` phase with `disable_context_writes=True` freezes context updates so evaluation observations do not leak into subsequent learning context.
- **Explicit unverified reporting:** Participant `reported_rationale` strings are stored and displayed as model-generated explanations, not verified descriptions of internal neural computation. Missing metrics (such as calibration with fewer than 5 evaluated predictions) remain null rather than estimated.

## 3. Event Envelope and Recorded Playback

Every persisted and streamed event uses the `ExperimentEvent` schema (`schema_version = "1.0.0"`):

- `event_id`, `run_id`, `branch_id`, monotonically increasing `sequence_number`
- `timestamp_utc` and simulation `tick`
- `event_type`, `source`, `visibility` (`participant`, `researcher`, `system`)
- Optional `correlation_id`, `causation_id`, and `component_id`
- Structured `payload`

`ExperimentPlayback.reconstruct(run_id)` replays persisted event streams chronologically into `PlaybackFrame` objects (`mode = "recorded_playback"`). The UI displays an explicit `RECORDED PLAYBACK (NO INFERENCE)` banner so recorded inspection is never confused with stochastic re-execution.

## 4. Reserved Extension Points

`GraphMemoryView` (`frontend/src/features/memory/`) and `NeuralComputationView` (`frontend/src/features/neural/`), plus event types `graph_retrieval`, `graph_modification`, `neural_intervention`, and `activation_measurement`, are reserved for later Arachne phases and stay explicitly marked unavailable in baseline experiments.

## 5. Experimental Protocol v2 Controls

Protocol v2 (`odyssey_cognitive_v2`, version `2.0.0`) strengthens experimental controls without modifying prompt templates:

- **Mandatory prediction targets (`EvaluationTarget`):** Each target defines `target_id`, `component_id`, `property_name`, `unit`, `kind`, `horizon_ticks`, `tolerance`, and `mandatory`. Missing, duplicate, invalid, and explicitly abstained predictions are recorded explicitly rather than omitted from evaluation.
- **Deterministic baselines (`BaselinePredictor`):** Persistence and linear extrapolation predictions are generated before each simulation step from causal participant-visible history only. Linear extrapolation reports `unavailable` until two distinct-tick observations exist.
- **Per-quantity metrics (`PredictionTracker.summary`):** Metrics (MAE, RMSE, mean signed error, directional accuracy, within-tolerance rate, exact-match rate, coverage, abstention rate, calibration, and relative improvement over both baselines) are calculated separately per physical quantity and horizon. Incompatible physical units are never combined into one aggregate MAE.
- **Prediction feedback policy (`PredictionFeedbackPolicy`):** Defaults to `disabled`. When set to `resolved_outcomes`, the runner supplies only previously resolved participant predictions and observed values without exposing tolerances, errors, baseline predictions, or hidden simulation state.
- **Context integrity (`ContextIntegrityMonitor`):** Records submitted message counts, diagnostic character sizes, advisory estimated tokens, backend-reported input tokens, cached token counts, context transformations, and server truncation flags. Character-based context truncation and `max_chars`/`max_context_chars` budgets are not enforced. Pre-request eligibility checks configured token capacity against reserved completion tokens; when capacity is unknown, the inference backend enforces its own limits. Estimated token counts are advisory and never block requests or cause silent truncation. Prompt caching does not trigger false truncation warnings unless effective tokens drop abnormally. Backend-reported context overflows and `strict_integrity=True` authoritative violations transition the experiment cleanly to `failed`.

## 6. Reasoning Budgets and Provider Controls

Reasoning model controls stay inside `src/asl/inference/` (`SamplingConfig`, `TokenUsage`, `providers.py`, and `OpenAICompatibleBackend`) and stay separate from `ExperimentRunner`:

- **Explicit provider profiles (`ProviderProfile`):** Researchers select `generic`, `dashscope` (Alibaba / DashScope), or `openrouter`. Unknown providers, unsupported reasoning options, mutually exclusive settings (`reasoning_budget_tokens` with `reasoning_effort`, or `reasoning_enabled=False` with budget/effort), and insufficient completion headroom raise explicit `InferenceConfigError` errors rather than being ignored silently.
- **Provider parameter mapping:**
  - `generic`: sends `max_tokens` and rejects reasoning-specific fields.
  - `dashscope`: maps settings to `enable_thinking`, `thinking_budget`, `reasoning_effort` (`low`, `medium`, `high`, `xhigh`), and `max_completion_tokens`.
  - `openrouter`: maps settings to `reasoning: {enabled, max_tokens, effort}` (`none` through `max`) and `max_tokens`.
- **Headroom and token accounting without double-counting:** Providers that count reasoning tokens inside completion tokens (`output_tokens`) require `effective_completion_limit - reasoning_budget_tokens >= 128` so structured participant output can complete. `TokenUsage` and `BudgetUsage` track `input_tokens`, `cached_input_tokens`, `reasoning_tokens`, `answer_tokens` (`output_tokens - reasoning_tokens` when both are reported), `output_tokens` (total completion tokens), and `total_tokens` without adding reasoning tokens twice. Missing provider counts remain `None`.
- **Explicit exhaustion classification:** `INFERENCE_COMPLETED`, `INFERENCE_FAILED`, `PARTICIPANT_PARSE_FAILED`, and `EXPERIMENT_BUDGET_EXHAUSTED` events distinguish `reasoning_budget_exhausted`, `response_truncated`, `context_overflow`, and `experiment_budget_exhausted` (`max_reasoning_tokens`, `max_output_tokens`, `max_total_tokens`, `max_input_tokens`, `max_ticks`, `max_inference_requests`).

## 7. Versioned Participant Prompts

Participant prompt text lives outside application source under `prompts/participant/<prompt_id>/`:

- **Prompt bundle files:** Each directory stores `manifest.toml` (`prompt_id`, `version`, `description`, `required_variables`, `supported_response_schema_version`), `system.md`, and `tick.md` under Git version control.
- **Safe single-pass rendering (`src/asl/experiments/prompts.py`):** Templates permit only the 10 explicit context variables (`operating_manual`, `protocol_settings`, `observation`, `observation_id`, `tick`, `tick_duration_s`, `required_prediction_targets`, `previous_action_outcome`, `prediction_feedback`, `retry_feedback`) and non-nested `{{#if var}}...{{/if}}` optional sections. Expressions, attribute traversal, and arbitrary code execution are rejected before execution starts.
- **Prompt baselines:** `p0` preserves the original ASL baseline instructions byte-for-byte. `p1` adds explicit cognitive evaluation steps without adding domain knowledge, causal rules, or solutions, and preserves P0-equivalent system instructions.
- **Immutability and provenance:** `ExperimentRunner` loads and freezes the prompt bundle when initialized, records `prompt_id`, `prompt_version`, `prompt_hashes`, `prompt_templates`, and `response_schema_version` in `ExperimentManifest`, and logs exact rendered `messages` on every `INFERENCE_REQUESTED` event. Subsequent edits or deletions of prompt files do not affect running experiments, checkpoint branches, or recorded inspection. Prediction feedback remains independent of prompt version.

## 8. Participant Journal

Narrative prompt variants (`p2_journal`, `p3_journal`, `p4_journal`) enable a free-form private participant journal via response schema version `2.0.0` (`ParticipantResponseV2`), while original prompts (`p0`, `p1`, `p2`, `p3`, `p4`) remain on schema `1.0.0` for controlled comparisons:

- **Schema and optionality:** `ParticipantResponseV2` adds a nullable `journal_entry: str | None = None` field with no minimum length and no per-tick requirement. Schema `1.0.0` continues rejecting `journal_entry`.
- **Single-request capture and verbatim storage:** When a non-empty `journal_entry` is returned during the existing tick inference request, `ExperimentRunner` records a `PARTICIPANT_JOURNAL_ENTRY` event (`visibility = "researcher"`) containing the verbatim text, `tick`, `observation_id`, `request_id`, character count, and client-estimated token count (`token_measurement_source = "client_estimated"`). No secondary inference requests or automated interpretations are performed.
- **Context and evaluation isolation:** Journal entries flow only through the active `ContextPolicy` (`full`, `bounded`, `stateless`) and `EvaluationConfig` write-isolation rules. No separate journal memory store exists.
- **Persistence and playback:** Entries persist across checkpoints, counterfactual branches, JSONL + manifest exports, and offline `ExperimentPlayback` frames, and render chronologically in the research console's dedicated Journal view separately from operational cognition.

## 10. Odyssey v2.0.0 Crew and Cryogenic Integration

- **Versioned scenarios:** Original Odyssey v`1.1.0` (nine components, two active crew) remains preserved alongside v`2.0.0` (six crew members, six independent cryopods, and derived `medical_subsystem`) across three initial configurations: `all_alive`, `all_deceased`, and `effie_sole_survivor`.
- **Prompt agreement validation:** `ExperimentManifest` records `crew_configuration`, the state-derived `initial_crew_status_report`, and the version-specific manual digest. `ExperimentRunner` validates that narrative prompts (`p2*`, `p3*`, `p4*`) agree with the initial crew configuration before creating a run.
- **Research console:** The Crew view displays medical status, consciousness, vitals sensor availability, cryopod temperature, power, containment integrity, warnings, and manual cryopod fault injection through `InterventionDialog`.
