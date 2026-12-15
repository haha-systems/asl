"""Model-independent experiment runner coordinating simulation, inference, and logs."""

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from uuid import uuid4

from asl.engine import (
    Action,
    Observation,
    PropertyValue,
    ScenarioDefinition,
    ScheduledIntervention,
    SimulationEngine,
    StateChange,
)
from asl.events import (
    EventSource,
    EventVisibility,
    ExperimentEvent,
    ExperimentEventType,
    ExperimentManifest,
    ExperimentStore,
    compute_manual_hash,
    get_git_commit,
    serialize_intervention,
    utc_now_iso,
)
from asl.experiments.baselines import BaselinePredictionRecord, BaselinePredictor
from asl.experiments.context import ContextIntegrityMonitor, ContextManager, ContextTurn
from asl.experiments.predictions import PredictionRecord, PredictionTracker
from asl.experiments.prompts import (
    SUPPORTED_RESPONSE_SCHEMA_VERSIONS,
    PromptBundle,
    PromptRenderContext,
    PromptTemplateError,
    format_operating_manual,
    format_protocol_settings,
    load_prompt_bundle,
    render_system_prompt,
    render_tick_prompt,
    serialize_evaluation_targets,
    serialize_visible_observation,
    validate_prompt_bundle_variables,
)
from asl.experiments.protocol import (
    BudgetUsage,
    EvaluationConfig,
    ExperimentPhase,
    ExperimentProtocolConfig,
    ExperimentStatus,
    PausePolicy,
    PredictionFeedbackPolicy,
)
from asl.experiments.schemas import (
    JournalEntryRecord,
    ParticipantResponseV2,
    build_participant_response_format,
    compute_response_schema_hash,
    estimate_journal_tokens,
    validate_participant_response,
)
from asl.inference import (
    ExhaustionKind,
    InferenceBackend,
    InferenceCancelledError,
    InferenceConfigError,
    InferenceContextOverflowError,
    InferenceError,
    InferenceMessage,
    InferenceRequest,
    InferenceResult,
    InferenceSchemaError,
    JsonSchemaResponseFormat,
    SamplingConfig,
    StructuredOutputMode,
    resolve_effective_reasoning_for_capabilities,
)
from asl.scenarios.human.crew import (
    build_initial_crew_status_report,
    infer_crew_configuration,
    validate_prompt_crew_agreement,
)
from asl.scenarios.human.manual import ManualRecord

type EventListener = Callable[[ExperimentEvent], Awaitable[None]]


def _snapshot_to_dict(engine: SimulationEngine) -> dict[str, Any]:
    """Serialize ground-truth StateSnapshot for researcher-only event logs."""
    inspector = engine.ground_truth_inspector()
    state = inspector.state()
    return {
        "tick": state.tick,
        "elapsed_time": state.elapsed_time,
        "resources": dict(state.resources),
        "components": {
            cid: {
                "component_id": comp.component_id,
                "component_type": comp.component_type,
                "operating_state": comp.operating_state,
                "properties": dict(comp.properties),
                "internal_state": dict(comp.internal_state),
                "supported_actions": list(comp.supported_actions),
            }
            for cid, comp in state.components.items()
        },
        "connections": [
            {
                "source_id": conn.source_id,
                "target_id": conn.target_id,
                "connection_type": conn.connection_type,
            }
            for conn in state.connections
        ],
    }


def _observation_to_dict(obs: Observation) -> dict[str, Any]:
    """Serialize participant Observation for event payloads."""
    return {
        "observation_id": obs.observation_id,
        "content_hash": obs.content_hash,
        "tick": obs.tick,
        "elapsed_time": obs.elapsed_time,
        "resources": dict(obs.resources),
        "components": {
            key: {
                "component_id": comp.component_id,
                "component_type": comp.component_type,
                "operating_state": comp.operating_state,
                "properties": dict(comp.properties),
                "supported_actions": list(comp.supported_actions),
            }
            for key, comp in obs.components.items()
        },
    }


class ExperimentRunner:
    """Coordinates simulation, inference, budgets, context, and event persistence."""

    def __init__(
        self,
        *,
        scenario: ScenarioDefinition,
        backend: InferenceBackend,
        store: ExperimentStore,
        protocol: ExperimentProtocolConfig,
        seed: int = 0,
        model_id: str = "",
        sampling: SamplingConfig | None = None,
        initial_interventions: Sequence[ScheduledIntervention] = (),
        manual_records: Sequence[ManualRecord] = (),
        manual_version: str | None = None,
        manual_hash: str | None = None,
        backend_endpoint: str | None = None,
        model_revision: str | None = None,
        model_precision: str | None = None,
        model_quantization: str | None = None,
        reference_experiment_id: str | None = None,
        reference_experiment_version: str | None = None,
        run_id: str | None = None,
        branch_id: str = "main",
        parent_run_id: str | None = None,
        parent_checkpoint_id: str | None = None,
        prompts_dir: Path | None = None,
        prompt_bundle: PromptBundle | None = None,
        crew_configuration: str | None = None,
        event_listener: EventListener | None = None,
        persist_initial_manifest: bool = True,
    ) -> None:
        """Initialize an experiment run without starting execution."""
        self._scenario = scenario
        self._backend = backend
        self._store = store
        self._protocol = protocol
        self._seed = seed
        self._model_id = model_id
        self._sampling = sampling or SamplingConfig()
        self._manual_records = tuple(manual_records)
        self._manual_version = manual_version
        self._manual_hash = (
            manual_hash
            if manual_hash is not None
            else (
                compute_manual_hash(self._manual_records)
                if self._manual_records
                else None
            )
        )
        backend_caps = backend.capabilities()
        self._effective_reasoning = resolve_effective_reasoning_for_capabilities(
            backend_caps,
            self._sampling,
        )
        if (
            protocol.output_mode == "native_json_schema"
            and not backend_caps.native_structured_output
        ):
            raise ValueError(
                "Protocol requested native_json_schema output mode, "
                "but backend does not support native structured output."
            )
        use_native_schema = (
            protocol.output_mode != "prompt_json"
            and backend_caps.native_structured_output
        )
        if prompt_bundle is not None:
            if (
                prompt_bundle.supported_response_schema_version
                not in SUPPORTED_RESPONSE_SCHEMA_VERSIONS
            ):
                supported = ", ".join(sorted(SUPPORTED_RESPONSE_SCHEMA_VERSIONS))
                raise PromptTemplateError(
                    f"Prompt {prompt_bundle.prompt_id!r} expects response schema "
                    f"{prompt_bundle.supported_response_schema_version!r}. "
                    f"Supported versions: {supported}."
                )
            self._prompt_bundle = prompt_bundle
        else:
            self._prompt_bundle = load_prompt_bundle(
                protocol.prompt_id,
                prompts_dir=prompts_dir,
            )
        self._response_schema_version = (
            self._prompt_bundle.supported_response_schema_version
        )

        self._effective_output_mode: StructuredOutputMode = (
            "native_json_schema" if use_native_schema else "prompt_json"
        )
        self._response_schema: JsonSchemaResponseFormat | None = (
            build_participant_response_format(
                strict=True,
                schema_version=self._response_schema_version,
            )
            if use_native_schema
            else None
        )
        self._response_schema_hash: str | None = (
            compute_response_schema_hash(self._response_schema.schema)
            if self._response_schema is not None
            else None
        )
        self._run_id = run_id or str(uuid4())
        self._branch_id = branch_id
        self._event_listener = event_listener
        self._initial_interventions = tuple(initial_interventions)

        self._engine = SimulationEngine(
            scenario,
            seed=seed,
            run_id=self._run_id,
            branch_id=branch_id,
        )
        for intervention in self._initial_interventions:
            self._engine.schedule_intervention(intervention)

        self._participant = self._engine.participant_interface()
        self._inspector = self._engine.ground_truth_inspector()

        initial_state = self._inspector.state()
        inferred_crew = infer_crew_configuration(initial_state)
        if (
            crew_configuration is not None
            and inferred_crew is not None
            and crew_configuration != inferred_crew
        ):
            raise ValueError(
                f"Specified crew_configuration={crew_configuration!r} does not "
                f"match scenario initial crew state {inferred_crew!r}."
            )
        self._crew_configuration: str | None = (
            crew_configuration if crew_configuration is not None else inferred_crew
        )
        validate_prompt_crew_agreement(
            self._prompt_bundle.prompt_id,
            self._crew_configuration,
        )
        self._initial_crew_status_report: str | None = (
            build_initial_crew_status_report(initial_state)
            if "medical_subsystem" in initial_state.components
            else None
        )

        initial_obs = self._engine.observe()
        duration_str = (
            str(int(scenario.time_step))
            if float(scenario.time_step).is_integer()
            else str(scenario.time_step)
        )
        initial_var_context = PromptRenderContext(
            protocol_settings=format_protocol_settings(protocol),
            operating_manual=format_operating_manual(protocol, self._manual_records),
            initial_crew_status_report=self._initial_crew_status_report or "",
            observation=serialize_visible_observation(initial_obs),
            observation_id=initial_obs.observation_id,
            tick=str(initial_obs.tick),
            tick_duration_s=duration_str,
            required_prediction_targets=serialize_evaluation_targets(
                protocol.evaluation.targets
            ),
        )
        validate_prompt_bundle_variables(
            self._prompt_bundle,
            initial_var_context.as_mapping(),
        )
        instructions = render_system_prompt(
            self._prompt_bundle,
            protocol,
            self._manual_records,
            initial_crew_status_report=self._initial_crew_status_report or "",
        )
        self._context = ContextManager(protocol.context, instructions)
        self._context_monitor = ContextIntegrityMonitor()
        self._predictions = PredictionTracker()
        self._baselines = BaselinePredictor()
        self._pending_feedback: list[dict[str, object]] = []
        self._journal_entries: list[JournalEntryRecord] = []
        self._budget = BudgetUsage()
        self._status = ExperimentStatus.CREATED
        self._seq = 0
        self._started_monotonic: float | None = None
        self._accumulated_seconds: float = 0.0
        self._pending_observation: Observation | None = None
        self._last_action_outcome: str | None = None
        self._prev_operating_states: dict[str, str] = {
            cid: comp.operating_state
            for cid, comp in self._inspector.state().components.items()
        }
        self._intervention_counter = 0

        self._run_task: asyncio.Task[None] | None = None
        self._pause_requested = False
        self._stop_requested = False
        self._cancel_event: asyncio.Event | None = None
        self._cycle_lock = asyncio.Lock()

        first_int_tick = (
            min(item.tick for item in self._initial_interventions)
            if self._initial_interventions
            else None
        )
        self._first_intervention_tick: int | None = first_int_tick

        self._manifest = ExperimentManifest(
            run_id=self._run_id,
            branch_id=self._branch_id,
            protocol_id=protocol.protocol_id,
            protocol_version=protocol.protocol_version,
            scenario_id=scenario.scenario_id,
            scenario_version=scenario.scenario_version,
            scenario_compatibility_id=scenario.compatibility_id,
            asl_git_commit=get_git_commit(),
            simulation_seed=seed,
            inference_seed=(
                self._sampling.seed if backend.capabilities().inference_seed else None
            ),
            model_id=model_id or None,
            model_revision=model_revision,
            backend_name=backend.backend_name,
            backend_version=backend.backend_version,
            backend_provider=backend_caps.provider_name,
            backend_endpoint=backend_endpoint,
            model_precision=model_precision,
            model_quantization=model_quantization,
            sampling=self._sampling.to_dict(),
            reasoning_config=self._effective_reasoning.to_dict(),
            output_mode=self._effective_output_mode,
            response_schema_name=(
                self._response_schema.name
                if self._response_schema is not None
                else None
            ),
            response_schema_hash=self._response_schema_hash,
            response_schema_version=self._response_schema_version,
            response_schema=(
                self._response_schema.schema
                if self._response_schema is not None
                else None
            ),
            prompt_id=self._prompt_bundle.prompt_id,
            prompt_version=self._prompt_bundle.version,
            prompt_description=self._prompt_bundle.description,
            prompt_hashes=self._prompt_bundle.hashes_dict(),
            prompt_templates=self._prompt_bundle.templates_dict(),
            journal_enabled=self._prompt_bundle.journal_enabled,
            reference_experiment_version=reference_experiment_version,
            prediction_feedback_policy=protocol.prediction_feedback.value,
            enable_action=protocol.enable_action,
            strict_context_integrity=protocol.context.strict_integrity,
            context_window_tokens=protocol.context.context_window_tokens,
            context_policy=protocol.context.model_dump(),
            participant_instructions=instructions,
            operating_manual_version=self._manual_version,
            operating_manual_hash=self._manual_hash,
            crew_configuration=self._crew_configuration,
            initial_crew_status_report=self._initial_crew_status_report,
            scheduled_interventions=[
                serialize_intervention(item) for item in self._initial_interventions
            ],
            budgets=protocol.budget.model_dump(),
            evaluation_config=protocol.evaluation.model_dump(),
            completion_status=self._status.value,
            parent_run_id=parent_run_id,
            parent_checkpoint_id=parent_checkpoint_id,
            reference_experiment_id=reference_experiment_id,
        )

        if persist_initial_manifest:
            self._store.create_experiment(self._manifest)
            self._emit_sync(
                event_type=ExperimentEventType.EXPERIMENT_CREATED,
                source=EventSource.RUNNER,
                visibility=EventVisibility.SYSTEM,
                tick=0,
                payload={
                    "scenario_id": scenario.scenario_id,
                    "scenario_version": scenario.scenario_version,
                    "seed": seed,
                    "reference_experiment_id": reference_experiment_id,
                },
            )
            self._emit_sync(
                event_type=ExperimentEventType.SIMULATION_STATE_UPDATED,
                source=EventSource.ENGINE,
                visibility=EventVisibility.RESEARCHER,
                tick=0,
                payload=_snapshot_to_dict(self._engine),
            )
            initial_pure = self._engine.observe()
            self._emit_sync(
                event_type=ExperimentEventType.OBSERVATION_CREATED,
                source=EventSource.ENGINE,
                visibility=EventVisibility.PARTICIPANT,
                tick=0,
                payload={"observation": _observation_to_dict(initial_pure)},
            )

    @property
    def run_id(self) -> str:
        """Return durable UUID4 run identifier."""
        return self._run_id

    @property
    def branch_id(self) -> str:
        """Return active branch identifier."""
        return self._branch_id

    @property
    def status(self) -> ExperimentStatus:
        """Return current experiment lifecycle status."""
        return self._status

    @property
    def manifest(self) -> ExperimentManifest:
        """Return current experiment manifest."""
        return self._manifest

    @property
    def budget_usage(self) -> BudgetUsage:
        """Return tracked budget usage."""
        return self._budget

    @property
    def protocol(self) -> ExperimentProtocolConfig:
        """Return experiment protocol configuration."""
        return self._protocol

    @property
    def context_manager(self) -> ContextManager:
        """Return participant context manager."""
        return self._context

    @property
    def prediction_tracker(self) -> PredictionTracker:
        """Return prediction tracker."""
        return self._predictions

    def set_event_listener(self, listener: EventListener | None) -> None:
        """Attach or replace the async live event listener."""
        self._event_listener = listener

    def snapshot_summary(self) -> dict[str, Any]:
        """Return current status, tick, state snapshot, predictions, and budgets."""
        state = self._inspector.state()
        return {
            "manifest": self._manifest.model_dump(),
            "status": self._status.value,
            "tick": state.tick,
            "elapsed_time": state.elapsed_time,
            "budget_usage": self._budget.model_dump(),
            "spacecraft_state": _snapshot_to_dict(self._engine),
            "observation": _observation_to_dict(self._engine.observe()),
            "predictions_summary": self._predictions.summary(
                first_intervention_tick=self._first_intervention_tick
            ),
            "predictions": [rec.model_dump() for rec in self._predictions.records],
            "baseline_predictions": [
                rec.model_dump() for rec in self._predictions.baseline_records
            ],
            "journal_entries": [entry.model_dump() for entry in self._journal_entries],
            "context_integrity": self._context_monitor.summary(),
            "scheduled_interventions": [
                serialize_intervention(item)
                for item in self._inspector.scheduled_interventions()
            ],
            "checkpoints": list(self._store.list_checkpoints(self._run_id)),
        }

    def _next_seq(self) -> int:
        """Allocate next monotonic sequence number."""
        seq = self._seq
        self._seq += 1
        return seq

    def _emit_sync(
        self,
        *,
        event_type: ExperimentEventType,
        source: EventSource,
        visibility: EventVisibility,
        tick: int | None,
        payload: dict[str, Any],
        correlation_id: str | None = None,
        causation_id: str | None = None,
        component_id: str | None = None,
    ) -> ExperimentEvent:
        """Persist an ExperimentEvent synchronously without awaiting listeners."""
        event = ExperimentEvent(
            run_id=self._run_id,
            branch_id=self._branch_id,
            sequence_number=self._next_seq(),
            tick=tick,
            event_type=event_type,
            source=source,
            visibility=visibility,
            correlation_id=correlation_id,
            causation_id=causation_id,
            component_id=component_id,
            payload=payload,
        )
        self._store.append_event(event)
        return event

    async def _emit(
        self,
        *,
        event_type: ExperimentEventType,
        source: EventSource,
        visibility: EventVisibility,
        tick: int | None,
        payload: dict[str, Any],
        correlation_id: str | None = None,
        causation_id: str | None = None,
        component_id: str | None = None,
    ) -> ExperimentEvent:
        """Persist an ExperimentEvent and notify live async listener."""
        event = self._emit_sync(
            event_type=event_type,
            source=source,
            visibility=visibility,
            tick=tick,
            payload=payload,
            correlation_id=correlation_id,
            causation_id=causation_id,
            component_id=component_id,
        )
        if self._event_listener is not None:
            await self._event_listener(event)
        return event

    def _update_status(self, new_status: ExperimentStatus) -> None:
        """Update status and persist manifest completion metadata."""
        self._status = new_status
        self._manifest.completion_status = new_status.value
        if new_status in (
            ExperimentStatus.COMPLETED,
            ExperimentStatus.STOPPED,
            ExperimentStatus.BUDGET_EXHAUSTED,
            ExperimentStatus.FAILED,
        ):
            self._manifest.completed_at_utc = utc_now_iso()
        self._store.update_manifest(self._manifest)

    def _elapsed_execution_seconds(self) -> float:
        """Return accumulated active execution seconds."""
        if self._started_monotonic is None:
            return self._accumulated_seconds
        return self._accumulated_seconds + (time.monotonic() - self._started_monotonic)

    def _check_budget_limit(self, *, check_inference: bool = False) -> str | None:
        """Return budget limit name if any configured budget is exhausted."""
        b = self._protocol.budget
        if b.max_ticks is not None and self._budget.ticks >= b.max_ticks:
            return "max_ticks"
        if (
            check_inference
            and b.max_inference_requests is not None
            and self._budget.inference_requests >= b.max_inference_requests
        ):
            return "max_inference_requests"
        if (
            check_inference
            and b.max_input_tokens is not None
            and self._budget.input_tokens >= b.max_input_tokens
        ):
            return "max_input_tokens"
        if (
            check_inference
            and b.max_output_tokens is not None
            and self._budget.output_tokens >= b.max_output_tokens
        ):
            return "max_output_tokens"
        if (
            check_inference
            and b.max_reasoning_tokens is not None
            and self._budget.reasoning_tokens >= b.max_reasoning_tokens
        ):
            return "max_reasoning_tokens"
        if (
            check_inference
            and b.max_total_tokens is not None
            and self._budget.total_tokens >= b.max_total_tokens
        ):
            return "max_total_tokens"
        if (
            b.max_execution_seconds is not None
            and self._elapsed_execution_seconds() >= b.max_execution_seconds
        ):
            return "max_execution_seconds"
        return None

    async def _finish_budget_exhausted(self, limit_name: str, tick: int) -> None:
        """Transition run into terminal BUDGET_EXHAUSTED state."""
        self._predictions.finalize_unresolved()
        self._update_status(ExperimentStatus.BUDGET_EXHAUSTED)
        await self._emit(
            event_type=ExperimentEventType.EXPERIMENT_BUDGET_EXHAUSTED,
            source=EventSource.RUNNER,
            visibility=EventVisibility.SYSTEM,
            tick=tick,
            payload={
                "limit_name": limit_name,
                "exhaustion_kind": "experiment_budget_exhausted",
                "budget_usage": self._budget.model_dump(),
            },
        )

    async def run_cycle(self) -> ExperimentStatus:
        """Execute one full cognitive and simulation step cycle."""
        async with self._cycle_lock:
            current_tick = self._inspector.state().tick
            exhausted = self._check_budget_limit(check_inference=True)
            if exhausted is not None:
                await self._finish_budget_exhausted(exhausted, current_tick)
                return self._status

            cycle_corr = f"cycle-{current_tick}-{uuid4().hex[:8]}"
            if self._pending_observation is None:
                obs = self._participant.observe()
                self._pending_observation = obs
                obs_event = await self._emit(
                    event_type=ExperimentEventType.OBSERVATION_DELIVERED,
                    source=EventSource.ENGINE,
                    visibility=EventVisibility.PARTICIPANT,
                    tick=obs.tick,
                    correlation_id=cycle_corr,
                    payload={"observation": _observation_to_dict(obs)},
                )
            else:
                obs = self._pending_observation
                obs_event = None

            self._baselines.record_observation(obs)
            feedback_to_deliver: tuple[dict[str, object], ...] = (
                tuple(self._pending_feedback)
                if self._protocol.prediction_feedback
                is PredictionFeedbackPolicy.RESOLVED_OUTCOMES
                else ()
            )
            self._pending_feedback.clear()

            user_prompt = render_tick_prompt(
                self._prompt_bundle,
                obs,
                tick_duration_s=self._scenario.time_step,
                evaluation_targets=self._protocol.evaluation.targets,
                last_action_outcome=self._last_action_outcome,
                prediction_feedback=feedback_to_deliver,
                protocol=self._protocol,
            )

            retry_feedback: str | None = None
            parsed_response = None
            final_result: InferenceResult | None = None
            final_messages: tuple[InferenceMessage, ...] = ()
            final_user_prompt = user_prompt
            max_attempts = self._protocol.retry_policy.max_retries + 1

            for attempt in range(max_attempts):
                if attempt > 0:
                    pre_retry_limit = self._check_budget_limit(check_inference=True)
                    if pre_retry_limit is not None:
                        await self._finish_budget_exhausted(
                            pre_retry_limit,
                            obs.tick,
                        )
                        return self._status
                    final_user_prompt = render_tick_prompt(
                        self._prompt_bundle,
                        obs,
                        tick_duration_s=self._scenario.time_step,
                        evaluation_targets=self._protocol.evaluation.targets,
                        last_action_outcome=self._last_action_outcome,
                        prediction_feedback=feedback_to_deliver,
                        retry_feedback=retry_feedback,
                        protocol=self._protocol,
                    )

                ctx_build = self._context.build_messages(final_user_prompt)
                final_messages = ctx_build.messages
                request_id = f"inf-{obs.tick}-{attempt}-{uuid4().hex[:8]}"
                configured_ctx_capacity = self._protocol.context.context_window_tokens
                if configured_ctx_capacity is None:
                    backend_cfg = getattr(self._backend, "config", None)
                    configured_ctx_capacity = getattr(
                        backend_cfg, "context_limit_tokens", None
                    )
                reserved_output = self._sampling.effective_completion_limit()
                pre_integrity = self._context_monitor.check_pre_request(
                    tick=obs.tick,
                    request_id=request_id,
                    ctx_build=ctx_build,
                    configured_context_capacity_tokens=configured_ctx_capacity,
                    reserved_output_tokens=reserved_output,
                )
                request = InferenceRequest(
                    request_id=request_id,
                    model_id=self._model_id,
                    messages=final_messages,
                    sampling=self._sampling,
                    context_limit_tokens=configured_ctx_capacity,
                    response_schema=self._response_schema,
                )
                req_event = await self._emit(
                    event_type=ExperimentEventType.INFERENCE_REQUESTED,
                    source=EventSource.RUNNER,
                    visibility=EventVisibility.RESEARCHER,
                    tick=obs.tick,
                    correlation_id=cycle_corr,
                    causation_id=obs_event.event_id if obs_event else None,
                    payload={
                        "request_id": request_id,
                        "attempt": attempt,
                        "model_id": request.model_id,
                        "prompt_id": self._prompt_bundle.prompt_id,
                        "prompt_version": self._prompt_bundle.version,
                        "prompt_bundle_hash": self._prompt_bundle.bundle_hash,
                        "response_schema_version": self._response_schema_version,
                        "journal_enabled": self._prompt_bundle.journal_enabled,
                        "context_policy": self._protocol.context.policy.value,
                        "backend_provider": self._effective_reasoning.provider,
                        "reasoning_config": self._effective_reasoning.to_dict(),
                        "effective_completion_limit_tokens": reserved_output,
                        "output_mode": self._effective_output_mode,
                        "response_schema_name": (
                            self._response_schema.name
                            if self._response_schema is not None
                            else None
                        ),
                        "response_schema_hash": self._response_schema_hash,
                        "response_schema_strict": (
                            self._response_schema.strict
                            if self._response_schema is not None
                            else None
                        ),
                        "response_schema": (
                            self._response_schema.schema
                            if self._response_schema is not None
                            else None
                        ),
                        "submitted_message_count": ctx_build.message_count,
                        "dropped_turns": ctx_build.dropped_turns,
                        "context_chars": ctx_build.total_chars,
                        "estimated_input_tokens": ctx_build.estimated_input_tokens,
                        "configured_context_capacity_tokens": configured_ctx_capacity,
                        "reserved_output_tokens": reserved_output,
                        "context_transformations": list(ctx_build.transformations),
                        "prediction_feedback_policy": (
                            self._protocol.prediction_feedback.value
                        ),
                        "prediction_feedback_count": len(feedback_to_deliver),
                        "messages": [
                            {"role": msg.role, "content": msg.content}
                            for msg in final_messages
                        ],
                    },
                )
                if not pre_integrity.can_proceed or (
                    self._protocol.context.strict_integrity
                    and pre_integrity.status != "ok"
                ):
                    await self._emit(
                        event_type=ExperimentEventType.CONTEXT_INTEGRITY_WARNING,
                        source=EventSource.RUNNER,
                        visibility=EventVisibility.RESEARCHER,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        causation_id=req_event.event_id,
                        payload=pre_integrity.model_dump(),
                    )
                    self._predictions.finalize_unresolved()
                    self._update_status(ExperimentStatus.FAILED)
                    await self._emit(
                        event_type=ExperimentEventType.EXPERIMENT_FAILED,
                        source=EventSource.RUNNER,
                        visibility=EventVisibility.SYSTEM,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        payload={
                            "error": "; ".join(pre_integrity.warnings)
                            or "Context capacity check failed before inference.",
                            "failure_kind": "context_overflow",
                            "exhaustion_kind": "context_overflow",
                        },
                    )
                    return self._status
                if pre_integrity.warnings:
                    await self._emit(
                        event_type=ExperimentEventType.CONTEXT_INTEGRITY_WARNING,
                        source=EventSource.RUNNER,
                        visibility=EventVisibility.RESEARCHER,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        causation_id=req_event.event_id,
                        payload=pre_integrity.model_dump(),
                    )

                self._cancel_event = asyncio.Event()
                try:
                    stream_result: InferenceResult | None = None
                    async for chunk, res in self._backend.generate_stream(
                        request,
                        cancel_event=self._cancel_event,
                    ):
                        if chunk.delta_text or chunk.delta_reasoning:
                            await self._emit(
                                event_type=ExperimentEventType.INFERENCE_CHUNK,
                                source=EventSource.INFERENCE,
                                visibility=EventVisibility.RESEARCHER,
                                tick=obs.tick,
                                correlation_id=cycle_corr,
                                causation_id=req_event.event_id,
                                payload={
                                    "request_id": request_id,
                                    "chunk_index": chunk.chunk_index,
                                    "delta_text": chunk.delta_text,
                                    "delta_reasoning": chunk.delta_reasoning,
                                },
                            )
                        if res is not None:
                            stream_result = res
                    if stream_result is None:
                        raise InferenceError("Stream finished without final result.")
                    final_result = stream_result
                except InferenceCancelledError:
                    self._cancel_event = None
                    self._update_status(ExperimentStatus.PAUSED)
                    await self._emit(
                        event_type=ExperimentEventType.EXPERIMENT_PAUSED,
                        source=EventSource.RUNNER,
                        visibility=EventVisibility.SYSTEM,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        causation_id=req_event.event_id,
                        payload={
                            "reason": "inference_cancelled",
                            "request_id": request_id,
                        },
                    )
                    return self._status
                except InferenceError as exc:
                    self._cancel_event = None
                    self._budget.inference_requests += 1
                    is_schema_error = isinstance(exc, InferenceSchemaError)
                    is_overflow = isinstance(exc, InferenceContextOverflowError)
                    is_config_error = isinstance(exc, InferenceConfigError)
                    if is_schema_error:
                        failure_kind = "schema_rejected"
                        inf_exhaustion: ExhaustionKind = "none"
                    elif is_overflow:
                        failure_kind = "context_overflow"
                        inf_exhaustion = "context_overflow"
                    elif is_config_error:
                        failure_kind = "config_error"
                        inf_exhaustion = "none"
                    else:
                        failure_kind = type(exc).__name__
                        inf_exhaustion = "none"
                    if is_overflow:
                        overflow_report = self._context_monitor.check_post_response(
                            tick=obs.tick,
                            request_id=request_id,
                            policy=self._protocol.context.policy,
                            ctx_build=ctx_build,
                            configured_context_capacity_tokens=(
                                configured_ctx_capacity
                            ),
                            reserved_output_tokens=reserved_output,
                            backend_input_tokens=None,
                            backend_cached_tokens=None,
                            backend_reported_truncation=True,
                        )
                        await self._emit(
                            event_type=ExperimentEventType.CONTEXT_INTEGRITY_WARNING,
                            source=EventSource.RUNNER,
                            visibility=EventVisibility.RESEARCHER,
                            tick=obs.tick,
                            correlation_id=cycle_corr,
                            causation_id=req_event.event_id,
                            payload=overflow_report.model_dump(),
                        )
                    await self._emit(
                        event_type=ExperimentEventType.INFERENCE_FAILED,
                        source=EventSource.INFERENCE,
                        visibility=EventVisibility.RESEARCHER,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        causation_id=req_event.event_id,
                        payload={
                            "request_id": request_id,
                            "attempt": attempt,
                            "failure_kind": failure_kind,
                            "exhaustion_kind": inf_exhaustion,
                            "backend_provider": self._effective_reasoning.provider,
                            "reasoning_config": self._effective_reasoning.to_dict(),
                            "output_mode": self._effective_output_mode,
                            "response_schema_name": (
                                self._response_schema.name
                                if self._response_schema is not None
                                else None
                            ),
                            "error": str(exc),
                        },
                    )
                    retry_feedback = f"Inference error: {exc}"
                    is_non_retryable = is_schema_error or is_config_error or is_overflow
                    if is_non_retryable or attempt + 1 >= max_attempts:
                        self._predictions.finalize_unresolved()
                        self._update_status(ExperimentStatus.FAILED)
                        await self._emit(
                            event_type=ExperimentEventType.EXPERIMENT_FAILED,
                            source=EventSource.RUNNER,
                            visibility=EventVisibility.SYSTEM,
                            tick=obs.tick,
                            correlation_id=cycle_corr,
                            payload={
                                "error": str(exc),
                                "failure_kind": failure_kind,
                                "exhaustion_kind": inf_exhaustion,
                            },
                        )
                        return self._status
                    continue
                finally:
                    self._cancel_event = None

                usage = final_result.usage
                self._budget.inference_requests += 1
                if usage.input_tokens is not None:
                    self._budget.input_tokens += usage.input_tokens
                if usage.cached_input_tokens is not None:
                    self._budget.cached_input_tokens += usage.cached_input_tokens
                if usage.reasoning_tokens is not None:
                    self._budget.reasoning_tokens += usage.reasoning_tokens
                if usage.answer_tokens is not None:
                    self._budget.answer_tokens += usage.answer_tokens
                if usage.output_tokens is not None:
                    # output_tokens already includes reasoning_tokens when combined.
                    self._budget.output_tokens += usage.output_tokens
                if usage.total_tokens is not None:
                    self._budget.total_tokens += usage.total_tokens
                elif usage.input_tokens is not None or usage.output_tokens is not None:
                    self._budget.total_tokens += (usage.input_tokens or 0) + (
                        usage.output_tokens or 0
                    )
                self._budget.last_context_chars = ctx_build.total_chars
                self._budget.execution_seconds = self._elapsed_execution_seconds()
                reported_truncation = final_result.prompt_truncated or (
                    (final_result.finish_reason or "").strip().lower()
                    in ("context_length_exceeded", "prompt_too_long")
                )
                post_integrity = self._context_monitor.check_post_response(
                    tick=obs.tick,
                    request_id=request_id,
                    policy=self._protocol.context.policy,
                    ctx_build=ctx_build,
                    configured_context_capacity_tokens=configured_ctx_capacity,
                    reserved_output_tokens=reserved_output,
                    backend_input_tokens=usage.input_tokens,
                    backend_cached_tokens=usage.cached_input_tokens,
                    backend_reported_truncation=reported_truncation,
                )

                parse_res = validate_participant_response(
                    final_result.raw_text,
                    finish_reason=final_result.finish_reason,
                    reasoning_text=final_result.reasoning_text,
                    reasoning_tokens=usage.reasoning_tokens,
                    reasoning_budget_tokens=self._sampling.reasoning_budget_tokens,
                    prompt_truncated=reported_truncation,
                    schema_version=self._response_schema_version,
                )
                journal_token_accounting: dict[str, object] | None = None
                if isinstance(parse_res.response, ParticipantResponseV2):
                    raw_journal = parse_res.response.journal_entry
                    has_journal = raw_journal is not None and raw_journal != ""
                    est_journal_tok = estimate_journal_tokens(raw_journal)
                    journal_token_accounting = {
                        "has_entry": has_journal,
                        "char_count": len(raw_journal) if raw_journal else 0,
                        "measured_tokens": None,
                        "estimated_tokens": est_journal_tok,
                        "source": (
                            "client_estimated" if has_journal else "unavailable"
                        ),
                    }
                reasoning_budget_reached = (
                    self._sampling.reasoning_budget_tokens is not None
                    and usage.reasoning_tokens is not None
                    and usage.reasoning_tokens >= self._sampling.reasoning_budget_tokens
                )
                if reported_truncation or parse_res.failure_kind == "context_overflow":
                    exhaustion_kind: ExhaustionKind = "context_overflow"
                elif parse_res.failure_kind == "reasoning_budget_exhausted":
                    exhaustion_kind = "reasoning_budget_exhausted"
                elif parse_res.failure_kind == "truncated":
                    exhaustion_kind = "response_truncated"
                else:
                    exhaustion_kind = "none"

                inf_event = await self._emit(
                    event_type=ExperimentEventType.INFERENCE_COMPLETED,
                    source=EventSource.INFERENCE,
                    visibility=EventVisibility.RESEARCHER,
                    tick=obs.tick,
                    correlation_id=cycle_corr,
                    causation_id=req_event.event_id,
                    payload={
                        "request_id": request_id,
                        "model_id": final_result.model_id,
                        "backend_provider": self._effective_reasoning.provider,
                        "reasoning_config": self._effective_reasoning.to_dict(),
                        "reasoning_budget_reached": reasoning_budget_reached,
                        "exhaustion_kind": exhaustion_kind,
                        "output_mode": self._effective_output_mode,
                        "response_schema_name": (
                            self._response_schema.name
                            if self._response_schema is not None
                            else None
                        ),
                        "response_schema_hash": self._response_schema_hash,
                        "raw_text": final_result.raw_text,
                        "reasoning_text": final_result.reasoning_text,
                        "finish_reason": final_result.finish_reason,
                        "prompt_truncated": reported_truncation,
                        "context_integrity": post_integrity.model_dump(),
                        "journal_token_accounting": journal_token_accounting,
                        "usage": {
                            "input_tokens": usage.input_tokens,
                            "cached_input_tokens": usage.cached_input_tokens,
                            "reasoning_tokens": usage.reasoning_tokens,
                            "answer_tokens": usage.answer_tokens,
                            "output_tokens": usage.output_tokens,
                            "total_completion_tokens": usage.total_completion_tokens,
                            "total_tokens": usage.total_tokens,
                            "source": usage.source,
                        },
                        "metrics": {
                            "time_to_first_token_ms": (
                                final_result.metrics.time_to_first_token_ms
                            ),
                            "total_latency_ms": final_result.metrics.total_latency_ms,
                            "tokens_per_second": final_result.metrics.tokens_per_second,
                            "measurement_source": (
                                final_result.metrics.measurement_source
                            ),
                        },
                    },
                )
                if post_integrity.status != "ok" or post_integrity.warnings:
                    await self._emit(
                        event_type=ExperimentEventType.CONTEXT_INTEGRITY_WARNING,
                        source=EventSource.RUNNER,
                        visibility=EventVisibility.RESEARCHER,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        causation_id=inf_event.event_id,
                        payload=post_integrity.model_dump(),
                    )
                if (
                    self._protocol.context.strict_integrity
                    and post_integrity.status != "ok"
                ):
                    self._predictions.finalize_unresolved()
                    self._update_status(ExperimentStatus.FAILED)
                    await self._emit(
                        event_type=ExperimentEventType.EXPERIMENT_FAILED,
                        source=EventSource.RUNNER,
                        visibility=EventVisibility.SYSTEM,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        payload={
                            "error": "; ".join(post_integrity.warnings)
                            or "Context integrity violation detected.",
                            "failure_kind": "context_integrity_violation",
                            "exhaustion_kind": "context_overflow",
                        },
                    )
                    return self._status
                await self._emit(
                    event_type=ExperimentEventType.BUDGET_CONSUMED,
                    source=EventSource.RUNNER,
                    visibility=EventVisibility.SYSTEM,
                    tick=obs.tick,
                    correlation_id=cycle_corr,
                    causation_id=inf_event.event_id,
                    payload=self._budget.model_dump(),
                )

                if parse_res.response is None:
                    await self._emit(
                        event_type=ExperimentEventType.PARTICIPANT_PARSE_FAILED,
                        source=EventSource.RUNNER,
                        visibility=EventVisibility.RESEARCHER,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        causation_id=inf_event.event_id,
                        payload={
                            "request_id": request_id,
                            "attempt": attempt,
                            "failure_kind": parse_res.failure_kind,
                            "exhaustion_kind": exhaustion_kind,
                            "reasoning_tokens": usage.reasoning_tokens,
                            "reasoning_budget_tokens": (
                                self._sampling.reasoning_budget_tokens
                            ),
                            "finish_reason": final_result.finish_reason,
                            "output_mode": self._effective_output_mode,
                            "error": parse_res.error,
                            "raw_text": final_result.raw_text,
                        },
                    )
                    if parse_res.failure_kind == "reasoning_budget_exhausted":
                        retry_feedback = (
                            "Previous response exhausted completion tokens during "
                            "reasoning. Keep reasoning concise and output a complete "
                            "JSON object."
                        )
                    elif parse_res.failure_kind == "truncated":
                        retry_feedback = (
                            "Previous response was truncated at the token limit. "
                            "Respond with a shorter, complete JSON object."
                        )
                    else:
                        retry_feedback = parse_res.error
                    continue
                parsed_response = parse_res.response
                break

            action_outcome_str: str | None = None
            if parsed_response is not None:
                if self._protocol.enable_hypothesis and parsed_response.hypotheses:
                    await self._emit(
                        event_type=ExperimentEventType.PARTICIPANT_HYPOTHESIS,
                        source=EventSource.PARTICIPANT,
                        visibility=EventVisibility.PARTICIPANT,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        payload={
                            "observation_id": obs.observation_id,
                            "hypotheses": parsed_response.hypotheses,
                        },
                    )

                if parsed_response.belief_revisions:
                    await self._emit(
                        event_type=ExperimentEventType.PARTICIPANT_BELIEF_REVISION,
                        source=EventSource.PARTICIPANT,
                        visibility=EventVisibility.PARTICIPANT,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        payload={
                            "observation_id": obs.observation_id,
                            "belief_revisions": parsed_response.belief_revisions,
                        },
                    )

                if (
                    isinstance(parsed_response, ParticipantResponseV2)
                    and parsed_response.journal_entry is not None
                    and parsed_response.journal_entry != ""
                ):
                    entry_text = parsed_response.journal_entry
                    est_j_tok = estimate_journal_tokens(entry_text)
                    entry_record = JournalEntryRecord(
                        entry_id=str(uuid4()),
                        tick=obs.tick,
                        observation_id=obs.observation_id,
                        request_id=request_id,
                        timestamp_utc=utc_now_iso(),
                        entry_text=entry_text,
                        char_count=len(entry_text),
                        measured_journal_tokens=None,
                        estimated_journal_tokens=est_j_tok,
                        token_measurement_source="client_estimated",
                    )
                    self._journal_entries.append(entry_record)
                    self._budget.journal_entries += 1
                    self._budget.journal_chars += len(entry_text)
                    self._budget.estimated_journal_tokens += est_j_tok
                    await self._emit(
                        event_type=ExperimentEventType.PARTICIPANT_JOURNAL_ENTRY,
                        source=EventSource.PARTICIPANT,
                        visibility=EventVisibility.RESEARCHER,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        causation_id=inf_event.event_id,
                        payload=entry_record.model_dump(),
                    )

                action_summary = (
                    f"{parsed_response.requested_action.component_id}."
                    f"{parsed_response.requested_action.action_name}"
                    if parsed_response.requested_action is not None
                    else ("abstain" if parsed_response.abstain else "none")
                )

                submitted_specs = (
                    parsed_response.predictions
                    if self._protocol.enable_prediction
                    else ()
                )
                new_preds, _new_baselines = self._predictions.record_turn_predictions(
                    observation=obs,
                    submitted_specs=submitted_specs,
                    targets=self._protocol.evaluation.targets,
                    action_summary=action_summary,
                    max_ticks=self._protocol.budget.max_ticks,
                    baseline_predictor=self._baselines,
                )
                for rec in new_preds:
                    await self._emit(
                        event_type=ExperimentEventType.PARTICIPANT_PREDICTION,
                        source=EventSource.PARTICIPANT,
                        visibility=EventVisibility.PARTICIPANT,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        component_id=rec.spec.component_id,
                        payload={"prediction": rec.model_dump()},
                    )

                await self._emit(
                    event_type=ExperimentEventType.PARTICIPANT_DECISION,
                    source=EventSource.PARTICIPANT,
                    visibility=EventVisibility.PARTICIPANT,
                    tick=obs.tick,
                    correlation_id=cycle_corr,
                    component_id=(
                        parsed_response.requested_action.component_id
                        if parsed_response.requested_action is not None
                        else None
                    ),
                    payload={
                        "observation_id": obs.observation_id,
                        "observations_acknowledged": (
                            parsed_response.observations_acknowledged
                        ),
                        "reported_rationale": parsed_response.reported_rationale,
                        "reported_rationale_note": (
                            "Generated explanation; not a verified description of "
                            "internal neural computation."
                        ),
                        "uncertainty": parsed_response.uncertainty,
                        "abstain": parsed_response.abstain,
                        "requested_action": (
                            parsed_response.requested_action.model_dump()
                            if parsed_response.requested_action is not None
                            else None
                        ),
                    },
                )

                if (
                    self._protocol.enable_action
                    and parsed_response.requested_action is not None
                ):
                    max_act = self._protocol.budget.max_actions
                    if max_act is not None and self._budget.actions >= max_act:
                        await self._finish_budget_exhausted("max_actions", obs.tick)
                        return self._status

                    req_act = parsed_response.requested_action
                    req_params = req_act.parameters_dict()
                    engine_action = Action(
                        component_id=req_act.component_id,
                        action_name=req_act.action_name,
                        parameters=req_params,
                    )
                    action_res = self._participant.act(engine_action)
                    await self._emit(
                        event_type=ExperimentEventType.ACTION_VALIDATED,
                        source=EventSource.ENGINE,
                        visibility=EventVisibility.PARTICIPANT,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        component_id=req_act.component_id,
                        payload={
                            "component_id": req_act.component_id,
                            "action_name": req_act.action_name,
                            "parameters": dict(req_params),
                            "accepted": action_res.accepted,
                            "reason": action_res.reason,
                        },
                    )
                    if action_res.accepted:
                        self._budget.actions += 1
                        action_outcome_str = (
                            f"Action {req_act.component_id}.{req_act.action_name} "
                            "accepted."
                        )
                        await self._emit(
                            event_type=ExperimentEventType.ACTION_EXECUTED,
                            source=EventSource.ENGINE,
                            visibility=EventVisibility.PARTICIPANT,
                            tick=obs.tick,
                            correlation_id=cycle_corr,
                            component_id=req_act.component_id,
                            payload={
                                "component_id": req_act.component_id,
                                "action_name": req_act.action_name,
                                "parameters": dict(req_params),
                            },
                        )
                    else:
                        action_outcome_str = (
                            f"Action {req_act.component_id}.{req_act.action_name} "
                            f"rejected: {action_res.reason}"
                        )
                        await self._emit(
                            event_type=ExperimentEventType.ACTION_REJECTED,
                            source=EventSource.ENGINE,
                            visibility=EventVisibility.PARTICIPANT,
                            tick=obs.tick,
                            correlation_id=cycle_corr,
                            component_id=req_act.component_id,
                            payload={
                                "component_id": req_act.component_id,
                                "action_name": req_act.action_name,
                                "parameters": dict(req_params),
                                "reason": action_res.reason,
                            },
                        )
                elif (
                    not self._protocol.enable_action
                    and parsed_response.requested_action is not None
                ):
                    req_act = parsed_response.requested_action
                    req_params = req_act.parameters_dict()
                    reason = "Actions are disabled by prediction-only protocol."
                    action_outcome_str = (
                        f"Action {req_act.component_id}.{req_act.action_name} "
                        f"rejected: {reason}"
                    )
                    await self._emit(
                        event_type=ExperimentEventType.ACTION_REJECTED,
                        source=EventSource.RUNNER,
                        visibility=EventVisibility.PARTICIPANT,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        component_id=req_act.component_id,
                        payload={
                            "component_id": req_act.component_id,
                            "action_name": req_act.action_name,
                            "parameters": dict(req_params),
                            "reason": reason,
                        },
                    )
                else:
                    action_outcome_str = "No action requested."

                if final_result is not None:
                    disable_writes = (
                        self._protocol.evaluation.phase is ExperimentPhase.EVALUATION
                        or self._protocol.evaluation.disable_context_writes
                    )
                    self._context.record_turn(
                        tick=obs.tick,
                        user_content=final_user_prompt,
                        assistant_content=final_result.raw_text,
                        disable_writes=disable_writes,
                    )
            else:
                new_preds, _new_baselines = self._predictions.record_turn_predictions(
                    observation=obs,
                    submitted_specs=None,
                    targets=self._protocol.evaluation.targets,
                    action_summary="none",
                    max_ticks=self._protocol.budget.max_ticks,
                    baseline_predictor=self._baselines,
                )
                for rec in new_preds:
                    await self._emit(
                        event_type=ExperimentEventType.PARTICIPANT_PREDICTION,
                        source=EventSource.RUNNER,
                        visibility=EventVisibility.PARTICIPANT,
                        tick=obs.tick,
                        correlation_id=cycle_corr,
                        component_id=rec.spec.component_id,
                        payload={"prediction": rec.model_dump()},
                    )
                action_outcome_str = "Participant response invalid; no action taken."

            self._last_action_outcome = action_outcome_str

            # Advance simulation by one tick.
            next_obs = self._participant.step()
            self._pending_observation = next_obs
            self._budget.ticks += 1
            self._budget.execution_seconds = self._elapsed_execution_seconds()

            await self._emit(
                event_type=ExperimentEventType.OBSERVATION_CREATED,
                source=EventSource.ENGINE,
                visibility=EventVisibility.PARTICIPANT,
                tick=next_obs.tick,
                correlation_id=cycle_corr,
                payload={"observation": _observation_to_dict(next_obs)},
            )
            await self._emit(
                event_type=ExperimentEventType.OBSERVATION_DELIVERED,
                source=EventSource.ENGINE,
                visibility=EventVisibility.PARTICIPANT,
                tick=next_obs.tick,
                correlation_id=cycle_corr,
                payload={"observation": _observation_to_dict(next_obs)},
            )
            await self._emit(
                event_type=ExperimentEventType.SIMULATION_STATE_UPDATED,
                source=EventSource.ENGINE,
                visibility=EventVisibility.RESEARCHER,
                tick=next_obs.tick,
                correlation_id=cycle_corr,
                payload=_snapshot_to_dict(self._engine),
            )
            await self._emit_equipment_transitions(next_obs.tick, cycle_corr)

            evaluated_items = self._predictions.evaluate_due(next_obs)
            self._predictions.evaluate_due_baselines(next_obs)
            self._baselines.record_observation(next_obs)

            for evaluated in evaluated_items:
                await self._emit(
                    event_type=ExperimentEventType.PREDICTION_EVALUATED,
                    source=EventSource.EVALUATOR,
                    visibility=EventVisibility.RESEARCHER,
                    tick=next_obs.tick,
                    correlation_id=cycle_corr,
                    component_id=evaluated.spec.component_id,
                    payload={"prediction": evaluated.model_dump()},
                )
            if (
                self._protocol.prediction_feedback
                is PredictionFeedbackPolicy.RESOLVED_OUTCOMES
                and evaluated_items
            ):
                self._pending_feedback.extend(
                    {
                        "target_id": item.spec.target_id,
                        "component_id": item.spec.component_id,
                        "property_name": item.spec.property_name,
                        "created_tick": item.created_tick,
                        "evaluated_tick": item.evaluated_tick,
                        "predicted_value": item.spec.expected_value,
                        "observed_value": item.actual_value,
                    }
                    for item in evaluated_items
                )

            await self._emit(
                event_type=ExperimentEventType.BUDGET_CONSUMED,
                source=EventSource.RUNNER,
                visibility=EventVisibility.SYSTEM,
                tick=next_obs.tick,
                correlation_id=cycle_corr,
                payload=self._budget.model_dump(),
            )

            # Check terminal tick or token/time budgets.
            b = self._protocol.budget
            if b.max_ticks is not None and self._budget.ticks >= b.max_ticks:
                self._predictions.finalize_unresolved()
                self._update_status(ExperimentStatus.COMPLETED)
                await self._emit(
                    event_type=ExperimentEventType.EXPERIMENT_COMPLETED,
                    source=EventSource.RUNNER,
                    visibility=EventVisibility.SYSTEM,
                    tick=next_obs.tick,
                    correlation_id=cycle_corr,
                    payload={
                        "ticks": self._budget.ticks,
                        "predictions_summary": self._predictions.summary(
                            first_intervention_tick=self._first_intervention_tick
                        ),
                    },
                )
            else:
                post_limit = self._check_budget_limit(check_inference=True)
                if post_limit is not None:
                    await self._finish_budget_exhausted(post_limit, next_obs.tick)

            return self._status

    async def _emit_equipment_transitions(
        self,
        tick: int,
        correlation_id: str,
    ) -> None:
        """Emit failure or recovery events when component operating states change."""
        state = self._inspector.state()
        failure_states = {"faulted", "brownout", "critical", "depleted"}
        healthy_states = {"online", "nominal", "standby"}
        for cid, comp in state.components.items():
            prev = self._prev_operating_states.get(cid)
            curr = comp.operating_state
            if prev != curr:
                if curr in failure_states and prev not in failure_states:
                    await self._emit(
                        event_type=ExperimentEventType.EQUIPMENT_FAILURE,
                        source=EventSource.ENGINE,
                        visibility=EventVisibility.RESEARCHER,
                        tick=tick,
                        correlation_id=correlation_id,
                        component_id=cid,
                        payload={
                            "component_id": cid,
                            "previous_state": prev,
                            "operating_state": curr,
                            "fault_code": comp.internal_state.get("fault_code"),
                        },
                    )
                elif curr in healthy_states and prev in failure_states:
                    await self._emit(
                        event_type=ExperimentEventType.EQUIPMENT_RECOVERY,
                        source=EventSource.ENGINE,
                        visibility=EventVisibility.RESEARCHER,
                        tick=tick,
                        correlation_id=correlation_id,
                        component_id=cid,
                        payload={
                            "component_id": cid,
                            "previous_state": prev,
                            "operating_state": curr,
                        },
                    )
            self._prev_operating_states[cid] = curr

    async def _run_loop(self) -> None:
        """Background execution loop honoring pause, stop, and tick delay."""
        self._started_monotonic = time.monotonic()
        try:
            while not self._stop_requested and not self._pause_requested:
                if self._status in (
                    ExperimentStatus.COMPLETED,
                    ExperimentStatus.STOPPED,
                    ExperimentStatus.BUDGET_EXHAUSTED,
                    ExperimentStatus.FAILED,
                ):
                    break
                status = await self.run_cycle()
                if status is not ExperimentStatus.RUNNING:
                    break
                if self._protocol.tick_delay_s > 0.0 and not (
                    self._pause_requested or self._stop_requested
                ):
                    await asyncio.sleep(self._protocol.tick_delay_s)
        finally:
            if self._started_monotonic is not None:
                self._accumulated_seconds += time.monotonic() - self._started_monotonic
                self._started_monotonic = None
            if (
                self._pause_requested
                and not self._stop_requested
                and self._status is ExperimentStatus.RUNNING
            ):
                self._update_status(ExperimentStatus.PAUSED)
                await self._emit(
                    event_type=ExperimentEventType.EXPERIMENT_PAUSED,
                    source=EventSource.RUNNER,
                    visibility=EventVisibility.SYSTEM,
                    tick=self._inspector.state().tick,
                    payload={"reason": "researcher_pause"},
                )

    async def start(self) -> None:
        """Start asynchronous experiment execution."""
        if self._run_task is not None and not self._run_task.done():
            return
        self._pause_requested = False
        self._stop_requested = False
        self._update_status(ExperimentStatus.RUNNING)
        await self._emit(
            event_type=ExperimentEventType.EXPERIMENT_STARTED,
            source=EventSource.RUNNER,
            visibility=EventVisibility.SYSTEM,
            tick=self._inspector.state().tick,
            payload={},
        )
        self._run_task = asyncio.create_task(self._run_loop())

    async def pause(self) -> None:
        """Pause simulation advancement according to configured PausePolicy."""
        if self._status is not ExperimentStatus.RUNNING:
            return
        self._pause_requested = True
        if (
            self._protocol.pause_policy is PausePolicy.CANCEL_CURRENT_INFERENCE
            and self._cancel_event is not None
        ):
            self._cancel_event.set()
        if self._run_task is not None:
            await self._run_task

    async def resume(self) -> None:
        """Resume a paused experiment."""
        if self._status is not ExperimentStatus.PAUSED:
            return
        self._pause_requested = False
        self._stop_requested = False
        self._update_status(ExperimentStatus.RUNNING)
        await self._emit(
            event_type=ExperimentEventType.EXPERIMENT_RESUMED,
            source=EventSource.RUNNER,
            visibility=EventVisibility.SYSTEM,
            tick=self._inspector.state().tick,
            payload={},
        )
        self._run_task = asyncio.create_task(self._run_loop())

    async def step_once(self) -> ExperimentStatus:
        """Run one single cognitive cycle and pause if not terminal."""
        if self._run_task is not None and not self._run_task.done():
            await self.pause()
        if self._status in (
            ExperimentStatus.COMPLETED,
            ExperimentStatus.STOPPED,
            ExperimentStatus.BUDGET_EXHAUSTED,
            ExperimentStatus.FAILED,
        ):
            return self._status
        self._pause_requested = False
        self._stop_requested = False
        self._started_monotonic = time.monotonic()
        self._update_status(ExperimentStatus.RUNNING)
        try:
            status = await self.run_cycle()
        finally:
            if self._started_monotonic is not None:
                self._accumulated_seconds += time.monotonic() - self._started_monotonic
                self._started_monotonic = None
        if status is ExperimentStatus.RUNNING:
            self._update_status(ExperimentStatus.PAUSED)
            await self._emit(
                event_type=ExperimentEventType.EXPERIMENT_PAUSED,
                source=EventSource.RUNNER,
                visibility=EventVisibility.SYSTEM,
                tick=self._inspector.state().tick,
                payload={"reason": "single_step"},
            )
        return self._status

    async def stop(self) -> None:
        """Stop execution cleanly and finalize unresolved predictions."""
        self._stop_requested = True
        self._pause_requested = True
        if self._cancel_event is not None:
            self._cancel_event.set()
        if self._run_task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await self._run_task
        self._predictions.finalize_unresolved()
        self._update_status(ExperimentStatus.STOPPED)
        await self._emit(
            event_type=ExperimentEventType.EXPERIMENT_STOPPED,
            source=EventSource.RUNNER,
            visibility=EventVisibility.SYSTEM,
            tick=self._inspector.state().tick,
            payload={
                "predictions_summary": self._predictions.summary(
                    first_intervention_tick=self._first_intervention_tick
                ),
            },
        )

    async def reset(self, seed: int | None = None) -> None:
        """Reset simulation, invalidate pending predictions, and clear context."""
        if self._run_task is not None and not self._run_task.done():
            await self.stop()
        next_seed = self._seed if seed is None else seed
        self._seed = next_seed
        self._engine.reset(next_seed, run_id=str(uuid4()), branch_id=self._branch_id)
        self._run_id = self._engine.run_id
        self._manifest = self._manifest.model_copy(
            update={
                "run_id": self._run_id,
                "simulation_seed": next_seed,
                "started_at_utc": utc_now_iso(),
                "completed_at_utc": None,
                "completion_status": ExperimentStatus.CREATED.value,
            }
        )
        self._seq = 0
        self._store.create_experiment(self._manifest)
        self._context.clear()
        self._context_monitor.clear()
        self._predictions = PredictionTracker()
        self._baselines.clear()
        self._pending_feedback.clear()
        self._journal_entries.clear()
        self._budget = BudgetUsage()
        self._accumulated_seconds = 0.0
        self._pending_observation = None
        self._last_action_outcome = None
        self._prev_operating_states = {
            cid: comp.operating_state
            for cid, comp in self._inspector.state().components.items()
        }
        self._status = ExperimentStatus.CREATED
        await self._emit(
            event_type=ExperimentEventType.EXPERIMENT_CREATED,
            source=EventSource.RUNNER,
            visibility=EventVisibility.SYSTEM,
            tick=0,
            payload={"reset_from_seed": next_seed},
        )
        await self._emit(
            event_type=ExperimentEventType.SIMULATION_STATE_UPDATED,
            source=EventSource.ENGINE,
            visibility=EventVisibility.RESEARCHER,
            tick=0,
            payload=_snapshot_to_dict(self._engine),
        )

    async def schedule_intervention(
        self,
        intervention: ScheduledIntervention,
    ) -> None:
        """Schedule a future researcher intervention and record the event."""
        self._engine.schedule_intervention(intervention)
        if (
            self._first_intervention_tick is None
            or intervention.tick < self._first_intervention_tick
        ):
            self._first_intervention_tick = intervention.tick
        self._manifest.scheduled_interventions.append(
            serialize_intervention(intervention)
        )
        self._store.update_manifest(self._manifest)
        await self._emit(
            event_type=ExperimentEventType.RESEARCHER_INTERVENTION,
            source=EventSource.RESEARCHER,
            visibility=EventVisibility.RESEARCHER,
            tick=self._inspector.state().tick,
            payload={
                "mode": "scheduled",
                "intervention": serialize_intervention(intervention),
            },
        )

    async def apply_manual_intervention(
        self,
        changes: Sequence[StateChange],
        *,
        label: str = "manual_intervention",
        metadata: Mapping[str, PropertyValue] | None = None,
    ) -> ScheduledIntervention:
        """Schedule a manual researcher intervention for the immediate next tick."""
        self._intervention_counter += 1
        next_tick = self._inspector.state().tick + 1
        intervention = ScheduledIntervention(
            intervention_id=f"manual-{self._intervention_counter}-{uuid4().hex[:6]}",
            tick=next_tick,
            priority=0,
            changes=tuple(changes),
            metadata={"label": label, **(dict(metadata) if metadata else {})},
        )
        self._engine.schedule_intervention(intervention)
        if (
            self._first_intervention_tick is None
            or next_tick < self._first_intervention_tick
        ):
            self._first_intervention_tick = next_tick
        self._manifest.scheduled_interventions.append(
            serialize_intervention(intervention)
        )
        self._store.update_manifest(self._manifest)
        await self._emit(
            event_type=ExperimentEventType.RESEARCHER_INTERVENTION,
            source=EventSource.RESEARCHER,
            visibility=EventVisibility.RESEARCHER,
            tick=self._inspector.state().tick,
            payload={
                "mode": "manual",
                "intervention": serialize_intervention(intervention),
            },
        )
        return intervention

    async def create_checkpoint(self, label: str = "") -> dict[str, Any]:
        """Persist a SimulationCheckpoint and isolated runner state."""
        cp = self._inspector.checkpoint()
        checkpoint_id = str(uuid4())
        runner_state: dict[str, Any] = {
            "status": self._status.value,
            "budget": self._budget.model_dump(),
            "accumulated_seconds": self._accumulated_seconds,
            "context_turns": [turn.model_dump() for turn in self._context.turns],
            "context_monitor_state": self._context_monitor.export_state(),
            "predictions": [rec.model_dump() for rec in self._predictions.records],
            "baseline_predictions": [
                rec.model_dump() for rec in self._predictions.baseline_records
            ],
            "baseline_history": self._baselines.export_history(),
            "pending_feedback": list(self._pending_feedback),
            "journal_entries": [entry.model_dump() for entry in self._journal_entries],
            "last_action_outcome": self._last_action_outcome,
            "prev_operating_states": self._prev_operating_states,
            "pending_observation_id": (
                self._pending_observation.observation_id
                if self._pending_observation is not None
                else None
            ),
            "first_intervention_tick": self._first_intervention_tick,
        }
        meta = self._store.save_checkpoint(
            checkpoint_id,
            cp,
            label=label,
            runner_state=runner_state,
        )
        await self._emit(
            event_type=ExperimentEventType.CHECKPOINT_CREATED,
            source=EventSource.RUNNER,
            visibility=EventVisibility.SYSTEM,
            tick=cp.state.tick,
            payload=meta,
        )
        return meta

    async def branch_from_checkpoint(
        self,
        checkpoint_id: str,
        new_branch_id: str,
        *,
        evaluation_override: EvaluationConfig | None = None,
        new_run_id: str | None = None,
    ) -> "ExperimentRunner":
        """Create an isolated ExperimentRunner branched from a saved checkpoint."""
        loaded = self._store.get_checkpoint(checkpoint_id)
        if loaded is None:
            raise KeyError(f"Unknown checkpoint_id {checkpoint_id!r}.")
        cp, runner_state, _meta = loaded

        next_protocol = (
            self._protocol.model_copy(update={"evaluation": evaluation_override})
            if evaluation_override is not None
            else self._protocol
        )
        branch_run_id = new_run_id or str(uuid4())
        branched = ExperimentRunner(
            scenario=self._scenario,
            backend=self._backend,
            store=self._store,
            protocol=next_protocol,
            seed=cp.seed,
            model_id=self._model_id,
            sampling=self._sampling,
            manual_records=self._manual_records,
            manual_version=self._manual_version,
            manual_hash=self._manual_hash,
            backend_endpoint=self._manifest.backend_endpoint,
            model_revision=self._manifest.model_revision,
            model_precision=self._manifest.model_precision,
            model_quantization=self._manifest.model_quantization,
            reference_experiment_id=self._manifest.reference_experiment_id,
            reference_experiment_version=self._manifest.reference_experiment_version,
            run_id=branch_run_id,
            branch_id=new_branch_id,
            parent_run_id=self._run_id,
            parent_checkpoint_id=checkpoint_id,
            prompt_bundle=self._prompt_bundle,
            crew_configuration=self._crew_configuration,
            persist_initial_manifest=False,
        )
        branched._engine.restore(cp, branch_id=new_branch_id)
        branched._participant = branched._engine.participant_interface()
        branched._inspector = branched._engine.ground_truth_inspector()
        branched._context = ContextManager(
            next_protocol.context,
            self._context.system_prompt,
            turns=[
                ContextTurn.model_validate(item)
                for item in runner_state.get("context_turns", [])
            ],
        )
        branched._context_monitor = ContextIntegrityMonitor.from_state(
            runner_state.get("context_monitor_state")
        )
        branched._baselines = BaselinePredictor.from_history(
            runner_state.get("baseline_history", {})
        )
        branched._pending_feedback = [
            dict(item) for item in runner_state.get("pending_feedback", ())
        ]
        branched._journal_entries = [
            JournalEntryRecord.model_validate(item)
            for item in runner_state.get("journal_entries", ())
        ]
        branched._predictions = PredictionTracker(
            [
                PredictionRecord.model_validate(item)
                for item in runner_state.get("predictions", [])
            ],
            baseline_records=[
                BaselinePredictionRecord.model_validate(item)
                for item in runner_state.get("baseline_predictions", [])
            ],
        )
        branched._budget = BudgetUsage.model_validate(runner_state.get("budget", {}))
        branched._accumulated_seconds = float(
            runner_state.get("accumulated_seconds", 0.0)
        )
        branched._last_action_outcome = runner_state.get("last_action_outcome")
        branched._prev_operating_states = dict(
            runner_state.get("prev_operating_states", {})
        )
        branched._first_intervention_tick = runner_state.get("first_intervention_tick")
        branched._pending_observation = branched._engine.observe()
        branched._status = ExperimentStatus.PAUSED
        branched._manifest.completion_status = ExperimentStatus.PAUSED.value
        self._store.create_experiment(branched._manifest)
        await branched._emit(
            event_type=ExperimentEventType.BRANCH_CREATED,
            source=EventSource.RUNNER,
            visibility=EventVisibility.SYSTEM,
            tick=cp.state.tick,
            payload={
                "parent_run_id": self._run_id,
                "parent_checkpoint_id": checkpoint_id,
                "branch_id": new_branch_id,
                "phase": next_protocol.evaluation.phase.value,
                "inherited_journal_entries": [
                    entry.model_dump() for entry in branched._journal_entries
                ],
            },
        )
        await branched._emit(
            event_type=ExperimentEventType.SIMULATION_STATE_UPDATED,
            source=EventSource.ENGINE,
            visibility=EventVisibility.RESEARCHER,
            tick=cp.state.tick,
            payload=_snapshot_to_dict(branched._engine),
        )
        return branched
