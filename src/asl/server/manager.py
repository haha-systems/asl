"""Active experiment lifecycle manager and WebSocket fan-out."""

import asyncio
from collections import defaultdict
from typing import Any

from asl.engine import (
    AddComponentPropertyDelta,
    AddResourceDelta,
    ScheduledIntervention,
    SetComponentProperty,
    SetInternalState,
    SetOperatingState,
    SetResourceQuantity,
    StateChange,
)
from asl.events import ExperimentEvent, ExperimentPlayback, ExperimentStore
from asl.experiments import (
    EvaluationConfig,
    ExperimentPhase,
    ExperimentProtocolConfig,
    ExperimentRunner,
    build_scripted_participant_backend,
    get_reference_experiment,
)
from asl.inference import (
    InferenceBackend,
    OpenAICompatibleBackend,
    OpenAICompatibleConfig,
    SamplingConfig,
)
from asl.scenarios.human import (
    SCENARIO_VERSION,
    atmospheric_leakage,
    battery_failure,
    build_odyssey_scenario,
    coolant_pump_failure,
    equipment_replacement,
    get_odyssey_manual,
    increased_electrical_demand,
    oxygen_generator_failure,
    reduced_solar_generation,
)
from asl.server.schemas import (
    BackendConfigPayload,
    BranchRequest,
    CreateExperimentRequest,
    InterventionRequest,
)


def build_backend_from_payload(payload: BackendConfigPayload) -> InferenceBackend:
    """Instantiate an InferenceBackend from a request payload."""
    if payload.backend_type == "scripted":
        return build_scripted_participant_backend(
            payload.scripted_experiment_id,
            chunk_delay_s=payload.scripted_chunk_delay_s,
            native_structured_output=payload.native_structured_output,
        )
    return OpenAICompatibleBackend(
        OpenAICompatibleConfig(
            base_url=payload.base_url,
            model_id=payload.model_id,
            api_key=payload.api_key,
            timeout_s=payload.timeout_s,
            native_structured_output=payload.native_structured_output,
        )
    )


def _parse_change(raw: dict[str, Any]) -> StateChange:
    """Parse one explicit StateChange dictionary."""
    kind = raw["kind"]
    if kind == "SetComponentProperty":
        return SetComponentProperty(
            raw["component_id"],
            raw["property_name"],
            raw["value"],
        )
    if kind == "AddComponentPropertyDelta":
        return AddComponentPropertyDelta(
            raw["component_id"],
            raw["property_name"],
            raw["delta"],
        )
    if kind == "SetInternalState":
        return SetInternalState(raw["component_id"], raw["key"], raw["value"])
    if kind == "SetOperatingState":
        return SetOperatingState(raw["component_id"], raw["operating_state"])
    if kind == "AddResourceDelta":
        return AddResourceDelta(raw["resource_id"], raw["delta"])
    if kind == "SetResourceQuantity":
        return SetResourceQuantity(raw["resource_id"], raw["quantity"])
    raise ValueError(f"Unsupported StateChange kind {kind!r}.")


def _deep_merge_dicts(
    base: dict[str, Any],
    override: dict[str, Any],
) -> dict[str, Any]:
    """Recursively merge protocol override fields without discarding targets."""
    merged = dict(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge_dicts(merged[key], val)
        else:
            merged[key] = val
    return merged


def build_preset_intervention(
    req: InterventionRequest,
    *,
    target_tick: int,
) -> ScheduledIntervention:
    """Build an Odyssey preset or custom ScheduledIntervention."""
    preset = req.preset
    params = req.params
    if preset == "reduced_solar_generation":
        return reduced_solar_generation(
            target_tick,
            illumination=float(params.get("illumination", 0.30)),
            intervention_id=f"{req.label}-{target_tick}",
        )
    if preset == "battery_failure":
        return battery_failure(
            target_tick,
            recoverable=bool(params.get("recoverable", False)),
            intervention_id=f"{req.label}-{target_tick}",
        )
    if preset == "coolant_pump_failure":
        return coolant_pump_failure(
            target_tick,
            recoverable=bool(params.get("recoverable", True)),
            intervention_id=f"{req.label}-{target_tick}",
        )
    if preset == "oxygen_generator_failure":
        return oxygen_generator_failure(
            target_tick,
            recoverable=bool(params.get("recoverable", True)),
            intervention_id=f"{req.label}-{target_tick}",
        )
    if preset == "atmospheric_leakage":
        return atmospheric_leakage(
            target_tick,
            leak_rate_mol_s=float(params.get("leak_rate_mol_s", 0.10)),
            intervention_id=f"{req.label}-{target_tick}",
        )
    if preset == "increased_electrical_demand":
        return increased_electrical_demand(
            target_tick,
            extra_load_w=float(params.get("extra_load_w", 1600.0)),
            intervention_id=f"{req.label}-{target_tick}",
        )
    if preset == "equipment_replacement":
        return equipment_replacement(
            target_tick,
            str(params["component_id"]),
            dict(params["property_updates"]),
            intervention_id=f"{req.label}-{target_tick}",
        )
    if not req.changes:
        raise ValueError("Intervention must provide a preset or changes.")
    changes = tuple(_parse_change(c) for c in req.changes)
    return ScheduledIntervention(
        intervention_id=f"{req.label}-{target_tick}",
        tick=target_tick,
        priority=0,
        changes=changes,
        metadata={"label": req.label},
    )


class ExperimentManager:
    """Manages active experiment runners, persistence, and WebSocket subscribers."""

    def __init__(self, store: ExperimentStore) -> None:
        """Initialize manager around an ExperimentStore."""
        self._store = store
        self._runners: dict[str, ExperimentRunner] = {}
        self._subscribers: dict[str, set[asyncio.Queue[ExperimentEvent]]] = defaultdict(
            set
        )

    @property
    def store(self) -> ExperimentStore:
        """Return underlying ExperimentStore."""
        return self._store

    async def shutdown(self) -> None:
        """Stop all active runners cleanly on server shutdown."""
        for runner in list(self._runners.values()):
            await runner.stop()
        self._store.close()

    def get_runner(self, run_id: str) -> ExperimentRunner | None:
        """Return active ExperimentRunner by run_id, or None."""
        return self._runners.get(run_id)

    def subscribe(self, run_id: str) -> asyncio.Queue[ExperimentEvent]:
        """Register a live event queue for run_id."""
        queue: asyncio.Queue[ExperimentEvent] = asyncio.Queue()
        self._subscribers[run_id].add(queue)
        return queue

    def unsubscribe(
        self,
        run_id: str,
        queue: asyncio.Queue[ExperimentEvent],
    ) -> None:
        """Remove a live event queue for run_id."""
        subs = self._subscribers.get(run_id)
        if subs is not None:
            subs.discard(queue)
            if not subs:
                self._subscribers.pop(run_id, None)

    async def _broadcast_event(self, event: ExperimentEvent) -> None:
        """Deliver a persisted ExperimentEvent to all connected subscribers."""
        for queue in list(self._subscribers.get(event.run_id, ())):
            await queue.put(event)

    def create_experiment(self, req: CreateExperimentRequest) -> ExperimentRunner:
        """Create and register a new ExperimentRunner from request config."""
        if req.scenario_id != "odyssey_human_spacecraft":
            raise ValueError(f"Unknown scenario_id {req.scenario_id!r}.")
        scenario = build_odyssey_scenario()
        manual_records = get_odyssey_manual()

        ref_spec = (
            get_reference_experiment(req.reference_experiment_id)
            if req.reference_experiment_id is not None
            else None
        )
        if ref_spec is not None and req.protocol is not None:
            protocol_data = _deep_merge_dicts(
                ref_spec.protocol.model_dump(),
                req.protocol,
            )
            protocol = ExperimentProtocolConfig.model_validate(protocol_data)
        elif req.protocol is not None:
            protocol = ExperimentProtocolConfig.model_validate(req.protocol)
        elif ref_spec is not None:
            protocol = ref_spec.protocol
        else:
            protocol = ExperimentProtocolConfig()
        seed = req.seed if req.seed is not None else (ref_spec.seed if ref_spec else 42)
        backend_payload = req.backend
        if (
            backend_payload.backend_type == "scripted"
            and req.reference_experiment_id is not None
            and backend_payload.scripted_experiment_id == "exp_a_nominal"
        ):
            backend_payload = backend_payload.model_copy(
                update={"scripted_experiment_id": req.reference_experiment_id}
            )
        backend = build_backend_from_payload(backend_payload)

        sampling = SamplingConfig(
            temperature=float(req.sampling.get("temperature", 0.2)),
            top_p=float(req.sampling.get("top_p", 0.95)),
            max_tokens=int(req.sampling.get("max_tokens", 1024)),
            seed=req.sampling.get("seed"),
        )
        interventions = ref_spec.interventions if ref_spec is not None else ()
        if req.interventions:
            custom = [
                build_preset_intervention(
                    InterventionRequest.model_validate(item),
                    target_tick=int(item.get("tick", 1)),
                )
                for item in req.interventions
            ]
            interventions = (*interventions, *custom)

        model_id = backend_payload.model_id or (
            f"scripted-{backend_payload.scripted_experiment_id}"
            if backend_payload.backend_type == "scripted"
            else ""
        )
        runner = ExperimentRunner(
            scenario=scenario,
            backend=backend,
            store=self._store,
            protocol=protocol,
            seed=seed,
            model_id=model_id,
            sampling=sampling,
            initial_interventions=interventions,
            manual_records=manual_records,
            manual_version=SCENARIO_VERSION,
            backend_endpoint=(
                backend_payload.base_url
                if backend_payload.backend_type == "openai_compatible"
                else "scripted://local"
            ),
            reference_experiment_id=req.reference_experiment_id,
            reference_experiment_version=(
                ref_spec.experiment_version if ref_spec is not None else None
            ),
            event_listener=self._broadcast_event,
        )
        self._runners[runner.run_id] = runner
        return runner

    async def branch_experiment(
        self,
        run_id: str,
        req: BranchRequest,
    ) -> ExperimentRunner:
        """Create and register an isolated branch runner from a checkpoint."""
        parent = self._runners.get(run_id)
        if parent is None:
            raise KeyError(f"Active runner not found for {run_id!r}.")
        eval_override = (
            EvaluationConfig(
                phase=ExperimentPhase.EVALUATION,
                disable_context_writes=req.disable_context_writes,
                targets=parent.protocol.evaluation.targets,
            )
            if req.evaluation_phase
            else None
        )
        branched = await parent.branch_from_checkpoint(
            req.checkpoint_id,
            req.branch_id,
            evaluation_override=eval_override,
        )
        branched.set_event_listener(self._broadcast_event)
        self._runners[branched.run_id] = branched
        return branched

    def runner_summary(self, runner: ExperimentRunner) -> dict[str, Any]:
        """Return runner summary annotated with active runner state."""
        summary = runner.snapshot_summary()
        manifest = dict(summary["manifest"])
        manifest["is_active"] = True
        summary["manifest"] = manifest
        return summary

    async def reset_experiment(
        self,
        run_id: str,
        seed: int | None = None,
    ) -> dict[str, Any]:
        """Reset an active runner and register its new run identifier."""
        runner = self._runners.get(run_id)
        if runner is None:
            raise KeyError(f"No active experiment runner for {run_id!r}.")
        await runner.reset(seed)
        self._runners[runner.run_id] = runner
        return self.runner_summary(runner)

    def get_experiment_detail(self, run_id: str) -> dict[str, Any]:
        """Return live runner summary or reconstructed persisted summary."""
        runner = self._runners.get(run_id)
        if runner is not None:
            return self.runner_summary(runner)

        manifest = self._store.get_manifest(run_id)
        if manifest is None:
            raise KeyError(f"Unknown experiment run_id {run_id!r}.")
        playback = ExperimentPlayback(self._store).reconstruct(run_id)
        last_frame = playback.frames[-1] if playback.frames else None
        manifest_dict = manifest.model_dump()
        manifest_dict["is_active"] = False
        return {
            "manifest": manifest_dict,
            "status": manifest.completion_status,
            "tick": (
                last_frame.tick if last_frame and last_frame.tick is not None else 0
            ),
            "elapsed_time": (
                last_frame.spacecraft_state.get("elapsed_time", 0.0)
                if last_frame and last_frame.spacecraft_state
                else 0.0
            ),
            "budget_usage": {},
            "spacecraft_state": last_frame.spacecraft_state if last_frame else None,
            "observation": last_frame.observation if last_frame else None,
            "predictions_summary": {},
            "predictions": last_frame.predictions if last_frame else [],
            "baseline_predictions": [],
            "context_integrity": {},
            "scheduled_interventions": manifest.scheduled_interventions,
            "checkpoints": list(self._store.list_checkpoints(run_id)),
        }
