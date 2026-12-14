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
- **Context integrity (`ContextIntegrityMonitor`):** Records submitted message counts, character sizes, estimated and backend-reported input tokens, cached token counts, context transformations, and server truncation flags. Prompt caching does not trigger false truncation warnings unless effective tokens drop abnormally. When `strict_integrity=True`, confirmed or suspected truncation halts execution in `failed` state.
