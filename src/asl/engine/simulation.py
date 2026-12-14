"""Deterministic simulation engine, participant view, and inspector."""

import itertools
import math
import random
from collections.abc import Callable, Mapping, Sequence
from typing import Protocol, runtime_checkable

from asl.engine.changes import (
    ConflictPolicy,
    ProposedChange,
    resolve_and_apply_changes,
)
from asl.engine.errors import CheckpointError, InterventionError, ReplayError
from asl.engine.events import (
    EventType,
    ExperienceOperation,
    ExperienceOperationType,
    ExperienceReplayResult,
    ExperienceTrace,
    ParticipantEvent,
    ScheduledIntervention,
    SimulationCheckpoint,
    SimulationEvent,
)
from asl.engine.rules import ActionContext, RuleContext, RuleMetadata
from asl.engine.scenario import ScenarioDefinition
from asl.engine.types import (
    Action,
    ActionRecord,
    ActionRejectionVisibility,
    ActionResult,
    ComponentObservation,
    ComponentState,
    Observation,
    PropertyValue,
    StateSnapshot,
    validate_identifier,
    validate_seed,
)

_RUN_ID_COUNTER = itertools.count(1)


def _allocate_run_id(*, exclude: str | None = None) -> str:
    """Allocate a fresh non-random run identifier distinct from exclude."""
    while True:
        candidate = f"run-{next(_RUN_ID_COUNTER)}"
        if candidate != exclude:
            return candidate


@runtime_checkable
class ParticipantInterface(Protocol):
    """Participant-facing simulation protocol without ground-truth access."""

    def reset(self, seed: int) -> Observation:
        """Restore initial scenario state using the given random seed."""
        ...

    def observe(self) -> Observation:
        """Return permitted observations without changing simulation state."""
        ...

    def act(self, action: Action) -> ActionResult:
        """Validate and perform an action on the current state."""
        ...

    def step(self) -> Observation:
        """Advance the simulation by one tick and return observations."""
        ...


class SimulationParticipantView:
    """Restricted wrapper that exposes only participant operations."""

    __slots__ = ("_act", "_observe", "_reset", "_step")

    def __init__(
        self,
        *,
        reset_fn: Callable[[int], Observation],
        observe_fn: Callable[[], Observation],
        act_fn: Callable[[Action], ActionResult],
        step_fn: Callable[[], Observation],
    ) -> None:
        """Store bound participant methods without exposing the engine instance."""
        self._reset = reset_fn
        self._observe = observe_fn
        self._act = act_fn
        self._step = step_fn

    def reset(self, seed: int) -> Observation:
        """Restore initial scenario state using the given random seed."""
        return self._reset(seed)

    def observe(self) -> Observation:
        """Return permitted observations without changing simulation state."""
        return self._observe()

    def act(self, action: Action) -> ActionResult:
        """Validate and perform an action on the current state."""
        return self._act(action)

    def step(self) -> Observation:
        """Advance the simulation by one tick and return observations."""
        return self._step()


class GroundTruthInspector:
    """Read-only evaluation interface for ground-truth inspection and branching."""

    __slots__ = ("_engine",)

    def __init__(self, engine: "SimulationEngine") -> None:
        """Bind the inspector to a simulation engine instance."""
        self._engine = engine

    def state(self) -> StateSnapshot:
        """Return the current immutable ground-truth state snapshot."""
        return self._engine.ground_truth_state()

    def rules(self) -> tuple[RuleMetadata, ...]:
        """Return metadata for registered rules in canonical execution order."""
        return self._engine.rule_metadata()

    def action_history(self) -> tuple[ActionRecord, ...]:
        """Return all accepted actions and their execution ticks."""
        return self._engine.action_history()

    def event_history(self) -> tuple[SimulationEvent, ...]:
        """Return the complete ordered administrative event history."""
        return self._engine.event_history()

    def experience_trace(self) -> ExperienceTrace:
        """Return the complete input trace for exact experience replay."""
        return self._engine.experience_trace()

    def scheduled_interventions(self) -> tuple[ScheduledIntervention, ...]:
        """Return all pending scheduled interventions in execution order."""
        return self._engine.scheduled_interventions()

    def checkpoint(self) -> SimulationCheckpoint:
        """Return an immutable checkpoint of the current simulation state."""
        return self._engine.checkpoint()

    def branch(self, branch_id: str) -> "SimulationEngine":
        """Create an independent simulation branch without altering this engine."""
        return self._engine.branch(branch_id)

    def run_id(self) -> str:
        """Return the active simulation run identifier."""
        return self._engine.run_id

    def branch_id(self) -> str:
        """Return the active simulation branch identifier."""
        return self._engine.branch_id

    def seed(self) -> int:
        """Return the active random seed."""
        return self._engine.seed

    def time_step(self) -> float:
        """Return the configured simulation time step."""
        return self._engine.time_step


class SimulationEngine:
    """Deterministic, headless simulation engine for ASL scenarios."""

    def __init__(
        self,
        scenario: ScenarioDefinition,
        seed: int = 0,
        *,
        run_id: str | None = None,
        branch_id: str = "main",
    ) -> None:
        """Initialize the simulation engine from a validated scenario and seed."""
        self._scenario: ScenarioDefinition = scenario
        initial_run_id = (
            validate_identifier(run_id, "run_id")
            if run_id is not None
            else _allocate_run_id()
        )
        initial_branch_id = validate_identifier(branch_id, "branch_id")
        self._run_id: str = initial_run_id
        self._initial_branch_id: str = initial_branch_id
        self._branch_id: str = initial_branch_id
        self._seed: int = 0
        self._rng: random.Random = random.Random()
        self._state: StateSnapshot
        self._current_observation: Observation
        self._observations_by_id: dict[str, Observation] = {}
        self._action_history: list[ActionRecord] = []
        self._event_history: list[SimulationEvent] = []
        self._experience_operations: list[ExperienceOperation] = []
        self._next_event_sequence: int = 0
        self._next_participant_sequence: int = 0
        self._next_observation_sequence: int = 0
        self._next_delivery_sequence: int = 0
        self._pending_interventions: dict[str, ScheduledIntervention] = {}
        self._executed_intervention_ids: set[str] = set()
        self._initialize_run(
            seed,
            run_id=initial_run_id,
            branch_id=initial_branch_id,
        )

    @property
    def run_id(self) -> str:
        """Return the active simulation run identifier."""
        return self._run_id

    @property
    def branch_id(self) -> str:
        """Return the active simulation branch identifier."""
        return self._branch_id

    @property
    def seed(self) -> int:
        """Return the current random seed."""
        return self._seed

    @property
    def time_step(self) -> float:
        """Return the configured simulation time step."""
        return self._scenario.time_step

    def ground_truth_state(self) -> StateSnapshot:
        """Return the current immutable ground-truth state snapshot."""
        return self._state

    def rule_metadata(self) -> tuple[RuleMetadata, ...]:
        """Return registered rule metadata in canonical execution order."""
        return tuple(
            RuleMetadata(rule_id=rule.rule_id, priority=rule.priority)
            for rule in self._scenario.rules
        )

    def action_history(self) -> tuple[ActionRecord, ...]:
        """Return accepted actions recorded since the last reset."""
        return tuple(self._action_history)

    def event_history(self) -> tuple[SimulationEvent, ...]:
        """Return the complete ordered administrative event history."""
        return tuple(self._event_history)

    def participant_event_history(self) -> tuple[ParticipantEvent, ...]:
        """Return ordered participant-visible events without hidden metadata."""
        events: list[ParticipantEvent] = []
        for event in self._event_history:
            projected = event.to_participant_event()
            if projected is not None:
                events.append(projected)
        return tuple(events)

    def experience_trace(self) -> ExperienceTrace:
        """Return the complete input trace for exact experience replay."""
        return ExperienceTrace(
            scenario_id=self._scenario.compatibility_id,
            run_id=self._run_id,
            initial_branch_id=self._initial_branch_id,
            branch_id=self._branch_id,
            seed=self._seed,
            operations=tuple(self._experience_operations),
        )

    def scheduled_interventions(self) -> tuple[ScheduledIntervention, ...]:
        """Return pending interventions in deterministic execution order."""
        return tuple(
            sorted(
                self._pending_interventions.values(),
                key=lambda item: (item.tick, item.priority, item.intervention_id),
            )
        )

    def executed_intervention_ids(self) -> tuple[str, ...]:
        """Return identifiers of interventions executed since reset."""
        return tuple(sorted(self._executed_intervention_ids))

    def participant_interface(self) -> SimulationParticipantView:
        """Return a restricted participant view with delivery recording."""

        def _reset(seed: int) -> Observation:
            self.reset(seed)
            return self.deliver_observation()

        def _step() -> Observation:
            self.step()
            return self.deliver_observation()

        return SimulationParticipantView(
            reset_fn=_reset,
            observe_fn=self.deliver_observation,
            act_fn=self.act,
            step_fn=_step,
        )

    def ground_truth_inspector(self) -> GroundTruthInspector:
        """Return a read-only ground-truth inspector for evaluation."""
        return GroundTruthInspector(self)

    def _build_observation(
        self,
        state: StateSnapshot,
        observation_id: str,
    ) -> Observation:
        """Project state into an Observation with explicit observation_id."""
        spec = self._scenario.observation_spec
        perm_spec = self._scenario.action_permission_spec
        reserved_keys: set[str] = set()
        for cid, cs in spec.components.items():
            if cs.public_id is not None:
                reserved_keys.add(cs.public_id)
            elif cs.expose_component_id:
                reserved_keys.add(cid)

        observed_components: dict[str, ComponentObservation] = {}
        masked_index = 0
        for cid, comp_spec in spec.components.items():
            component = state.components[cid]
            if comp_spec.public_id is not None:
                obs_key = comp_spec.public_id
                obs_component_id: str | None = (
                    comp_spec.public_id if comp_spec.expose_component_id else None
                )
            elif comp_spec.expose_component_id:
                obs_key = cid
                obs_component_id = component.component_id
            else:
                while True:
                    candidate = f"component_{masked_index}"
                    masked_index += 1
                    if (
                        candidate not in reserved_keys
                        and candidate not in observed_components
                    ):
                        obs_key = candidate
                        break
                obs_component_id = None

            obs_component_type = (
                component.component_type if comp_spec.expose_component_type else None
            )
            visible_props: dict[str, PropertyValue] = {
                prop_name: component.properties[prop_name]
                for prop_name in comp_spec.observable_properties
            }
            if not comp_spec.expose_supported_actions:
                visible_actions: tuple[str, ...] = ()
            elif perm_spec is not None:
                perm = perm_spec.components.get(cid)
                visible_actions = perm.allowed_actions if perm is not None else ()
            else:
                visible_actions = component.supported_actions

            observed_components[obs_key] = ComponentObservation(
                component_id=obs_component_id,
                component_type=obs_component_type,
                operating_state=(
                    component.operating_state
                    if comp_spec.expose_operating_state
                    else None
                ),
                properties=visible_props,
                supported_actions=visible_actions,
            )

        observed_resources: dict[str, float] = (
            {rid: state.resources[rid] for rid in spec.observable_resources}
            if spec.expose_resources
            else {}
        )

        return Observation(
            tick=state.tick,
            elapsed_time=state.elapsed_time,
            components=observed_components,
            resources=observed_resources,
            observation_id=observation_id,
        )

    def _mint_observation(self, state: StateSnapshot) -> Observation:
        """Create and store a new observation with a unique provenance ID."""
        obs_seq = self._next_observation_sequence
        self._next_observation_sequence += 1
        obs_id = f"{self._run_id}:{self._branch_id}:obs{obs_seq}"
        observation = self._build_observation(state, obs_id)
        self._observations_by_id[obs_id] = observation
        self._current_observation = observation
        return observation

    def _record_event(
        self,
        *,
        event_type: EventType,
        tick: int,
        participant_visible: bool,
        participant_data: Mapping[str, PropertyValue],
        admin_data: Mapping[str, PropertyValue],
    ) -> SimulationEvent:
        """Append one structured event without altering state or RNG."""
        seq = self._next_event_sequence
        self._next_event_sequence += 1
        event_id = f"{self._run_id}:{self._branch_id}:e{seq}"

        participant_event_id: str | None = None
        participant_seq: int | None = None
        if participant_visible:
            participant_seq = self._next_participant_sequence
            self._next_participant_sequence += 1
            participant_event_id = (
                f"{self._run_id}:{self._branch_id}:p{participant_seq}"
            )

        event = SimulationEvent(
            event_id=event_id,
            branch_id=self._branch_id,
            tick=tick,
            sequence_number=seq,
            event_type=event_type,
            participant_visible=participant_visible,
            participant_event_id=participant_event_id,
            participant_sequence_number=participant_seq,
            participant_data=participant_data,
            admin_data=admin_data,
        )
        self._event_history.append(event)
        return event

    def _initialize_run(
        self,
        seed: int,
        *,
        run_id: str,
        branch_id: str,
    ) -> Observation:
        """Initialize run state, RNG, counters, and initial observation."""
        validated_seed = validate_seed(seed)
        validated_run_id = validate_identifier(run_id, "run_id")
        validated_branch_id = validate_identifier(branch_id, "branch_id")

        self._seed = validated_seed
        self._run_id = validated_run_id
        self._initial_branch_id = validated_branch_id
        self._branch_id = validated_branch_id
        self._rng = random.Random(validated_seed)

        initial_components: dict[str, ComponentState] = {}
        for cid, spec in self._scenario.components.items():
            initial_components[cid] = ComponentState(
                component_id=spec.component_id,
                component_type=spec.component_type,
                operating_state=spec.operating_state,
                properties=spec.properties,
                internal_state=spec.internal_state,
                supported_actions=spec.supported_actions,
            )

        initial_resources: dict[str, float] = {
            rid: spec.initial_quantity for rid, spec in self._scenario.resources.items()
        }

        self._state = StateSnapshot(
            tick=0,
            elapsed_time=0.0,
            components=initial_components,
            resources=initial_resources,
            connections=self._scenario.connections,
        )
        self._action_history = []
        self._event_history = []
        self._experience_operations = []
        self._observations_by_id = {}
        self._next_event_sequence = 0
        self._next_participant_sequence = 0
        self._next_observation_sequence = 0
        self._next_delivery_sequence = 0
        self._pending_interventions = {}
        self._executed_intervention_ids = set()

        initial_obs = self._mint_observation(self._state)
        self._record_event(
            event_type=EventType.SIMULATION_INITIALIZED,
            tick=0,
            participant_visible=True,
            participant_data={"tick": 0, "elapsed_time": 0.0},
            admin_data={
                "run_id": validated_run_id,
                "seed": validated_seed,
                "scenario_id": self._scenario.scenario_id,
                "scenario_version": self._scenario.scenario_version,
                "compatibility_id": self._scenario.compatibility_id,
                "time_step": self._scenario.time_step,
            },
        )
        return initial_obs

    def reset(
        self,
        seed: int,
        *,
        run_id: str | None = None,
        branch_id: str | None = None,
    ) -> Observation:
        """Restore initial scenario state and establish a new run identity."""
        validated_seed = validate_seed(seed)
        if run_id is None:
            next_run_id = _allocate_run_id(exclude=self._run_id)
        else:
            next_run_id = validate_identifier(run_id, "run_id")
            if next_run_id == self._run_id:
                raise ValueError(
                    "reset must establish a new run_id distinct from the current run."
                )
        next_branch = (
            validate_identifier(branch_id, "branch_id")
            if branch_id is not None
            else self._branch_id
        )
        return self._initialize_run(
            validated_seed,
            run_id=next_run_id,
            branch_id=next_branch,
        )

    def observe(self) -> Observation:
        """Return current observation without modifying state or recording events."""
        return self._current_observation

    def deliver_observation(
        self,
        *,
        new_observation: bool = False,
        observation_id: str | None = None,
    ) -> Observation:
        """Deliver an observation and record an independent delivery event."""
        if not isinstance(new_observation, bool):
            raise ValueError("new_observation must be a bool.")
        if new_observation and observation_id is not None:
            raise ValueError(
                "deliver_observation cannot set both new_observation and "
                "observation_id."
            )

        if observation_id is not None:
            target = self._observations_by_id.get(observation_id)
            if target is None:
                raise ValueError(f"Unknown observation_id {observation_id!r}.")
            observation = target
        elif new_observation:
            observation = self._mint_observation(self._state)
        else:
            observation = self._current_observation

        delivery_seq = self._next_delivery_sequence
        self._next_delivery_sequence += 1
        delivery_id = f"{self._run_id}:{self._branch_id}:del{delivery_seq}"

        self._record_event(
            event_type=EventType.OBSERVATION_DELIVERED,
            tick=observation.tick,
            participant_visible=True,
            participant_data={
                "observation_id": observation.observation_id,
                "content_hash": observation.content_hash,
                "delivery_id": delivery_id,
                "tick": observation.tick,
                "elapsed_time": observation.elapsed_time,
            },
            admin_data={
                "observation_id": observation.observation_id,
                "content_hash": observation.content_hash,
                "delivery_id": delivery_id,
                "tick": observation.tick,
                "observed_component_count": len(observation.components),
                "observed_resource_count": len(observation.resources),
            },
        )
        self._experience_operations.append(
            ExperienceOperation(
                operation_type=ExperienceOperationType.DELIVER_OBSERVATION,
                new_observation=new_observation,
                observation_id=observation_id,
            )
        )
        return observation

    def _filter_rejection_reason(self, diagnostic_reason: str) -> str | None:
        """Filter an action rejection reason according to ObservationSpec."""
        visibility = self._scenario.observation_spec.action_rejection_visibility
        if visibility is ActionRejectionVisibility.DETAILED:
            return diagnostic_reason
        if visibility is ActionRejectionVisibility.GENERIC:
            return "Action rejected."
        return None

    def _reject_action(
        self,
        action: Action,
        tick: int,
        category: str,
        diagnostic_reason: str,
        *,
        internal_component_id: str | None,
    ) -> ActionResult:
        """Record a rejected action event and return a filtered ActionResult."""
        participant_reason = self._filter_rejection_reason(diagnostic_reason)
        participant_data: dict[str, PropertyValue] = {
            "component_id": action.component_id,
            "action_name": action.action_name,
            "accepted": False,
        }
        if participant_reason is not None:
            participant_data["reason"] = participant_reason

        admin_data: dict[str, PropertyValue] = {
            "component_id": action.component_id,
            "action_name": action.action_name,
            "rejection_category": category,
            "diagnostic_reason": diagnostic_reason,
        }
        if internal_component_id is not None:
            admin_data["internal_component_id"] = internal_component_id

        self._record_event(
            event_type=EventType.ACTION_REJECTED,
            tick=tick,
            participant_visible=True,
            participant_data=participant_data,
            admin_data=admin_data,
        )
        return ActionResult(accepted=False, tick=tick, reason=participant_reason)

    def act(self, action: Action) -> ActionResult:
        """Validate permissions and preconditions, then apply an action."""
        current_state = self._state
        internal_cid, perm_denial = self._scenario.resolve_action_permission(
            action.component_id,
            action.action_name,
        )
        if internal_cid is None:
            assert perm_denial is not None
            self._experience_operations.append(
                ExperienceOperation(
                    operation_type=ExperienceOperationType.ACT,
                    action=action,
                )
            )
            return self._reject_action(
                action,
                current_state.tick,
                "permission_denied",
                perm_denial,
                internal_component_id=None,
            )

        if internal_cid not in current_state.components:
            self._experience_operations.append(
                ExperienceOperation(
                    operation_type=ExperienceOperationType.ACT,
                    action=action,
                )
            )
            return self._reject_action(
                action,
                current_state.tick,
                "unknown_component",
                f"Unknown component {internal_cid!r}.",
                internal_component_id=internal_cid,
            )

        component = current_state.components[internal_cid]
        if action.action_name not in component.supported_actions:
            self._experience_operations.append(
                ExperienceOperation(
                    operation_type=ExperienceOperationType.ACT,
                    action=action,
                )
            )
            return self._reject_action(
                action,
                current_state.tick,
                "unsupported_action",
                (
                    f"Component {internal_cid!r} does not support "
                    f"action {action.action_name!r}."
                ),
                internal_component_id=internal_cid,
            )

        handler = self._scenario.action_handlers.get(
            (component.component_type, action.action_name)
        )
        if handler is None:
            handler = self._scenario.action_handlers.get((None, action.action_name))
        if handler is None:
            self._experience_operations.append(
                ExperienceOperation(
                    operation_type=ExperienceOperationType.ACT,
                    action=action,
                )
            )
            return self._reject_action(
                action,
                current_state.tick,
                "missing_handler",
                f"No handler registered for action {action.action_name!r}.",
                internal_component_id=internal_cid,
            )

        resolved_action = Action(
            component_id=internal_cid,
            action_name=action.action_name,
            parameters=action.parameters,
        )
        rejection_reason = handler.validate(current_state, resolved_action)
        if rejection_reason is not None:
            self._experience_operations.append(
                ExperienceOperation(
                    operation_type=ExperienceOperationType.ACT,
                    action=action,
                )
            )
            return self._reject_action(
                action,
                current_state.tick,
                "validation_failed",
                rejection_reason,
                internal_component_id=internal_cid,
            )

        saved_rng_state = self._rng.getstate()
        try:
            context = ActionContext(
                state=current_state,
                time_step=self._scenario.time_step,
                rng=self._rng,
            )
            changes = handler.execute(context, resolved_action)
            source_id = f"action:{internal_cid}:{action.action_name}"
            proposals = [
                ProposedChange(
                    change=change,
                    priority=0,
                    source_id=source_id,
                    proposal_index=index,
                )
                for index, change in enumerate(changes)
            ]
            next_state = resolve_and_apply_changes(
                current_state,
                self._scenario.resources,
                proposals,
                ConflictPolicy.REJECT,
                next_tick=current_state.tick,
                next_elapsed_time=current_state.elapsed_time,
            )
        except Exception:
            self._rng.setstate(saved_rng_state)
            raise

        self._state = next_state
        self._mint_observation(next_state)
        self._action_history.append(ActionRecord(tick=next_state.tick, action=action))
        self._experience_operations.append(
            ExperienceOperation(
                operation_type=ExperienceOperationType.ACT,
                action=action,
            )
        )
        self._record_event(
            event_type=EventType.ACTION_ACCEPTED,
            tick=next_state.tick,
            participant_visible=True,
            participant_data={
                "component_id": action.component_id,
                "action_name": action.action_name,
                "accepted": True,
            },
            admin_data={
                "component_id": action.component_id,
                "internal_component_id": internal_cid,
                "action_name": action.action_name,
                "change_count": len(changes),
                "parameter_count": len(action.parameters),
            },
        )
        return ActionResult(accepted=True, tick=next_state.tick)

    def schedule_intervention(self, intervention: ScheduledIntervention) -> None:
        """Schedule an external intervention for a future simulation tick."""
        if not isinstance(intervention, ScheduledIntervention):
            raise InterventionError(
                "intervention must be a ScheduledIntervention instance."
            )
        if intervention.tick <= self._state.tick:
            raise InterventionError(
                f"Intervention {intervention.intervention_id!r} tick "
                f"{intervention.tick} must be greater than current tick "
                f"{self._state.tick}."
            )
        if (
            intervention.intervention_id in self._pending_interventions
            or intervention.intervention_id in self._executed_intervention_ids
        ):
            raise InterventionError(
                f"Intervention {intervention.intervention_id!r} is already registered."
            )
        self._pending_interventions[intervention.intervention_id] = intervention
        self._experience_operations.append(
            ExperienceOperation(
                operation_type=ExperienceOperationType.SCHEDULE_INTERVENTION,
                intervention=intervention,
            )
        )

    def step(self) -> Observation:
        """Advance the simulation by one tick with interventions before rules."""
        current_state = self._state
        next_tick = current_state.tick + 1
        next_elapsed_time = next_tick * self._scenario.time_step
        due_interventions = sorted(
            (
                item
                for item in self._pending_interventions.values()
                if item.tick == next_tick
            ),
            key=lambda item: (item.priority, item.intervention_id),
        )

        saved_rng_state = self._rng.getstate()
        try:
            rule_input_state = current_state
            if due_interventions:
                intervention_proposals: list[ProposedChange] = []
                for intervention in due_interventions:
                    source_id = f"intervention:{intervention.intervention_id}"
                    for index, change in enumerate(intervention.changes):
                        intervention_proposals.append(
                            ProposedChange(
                                change=change,
                                priority=intervention.priority,
                                source_id=source_id,
                                proposal_index=index,
                            )
                        )
                rule_input_state = resolve_and_apply_changes(
                    current_state,
                    self._scenario.resources,
                    intervention_proposals,
                    self._scenario.conflict_policy,
                    next_tick=current_state.tick,
                    next_elapsed_time=current_state.elapsed_time,
                )

            context = RuleContext(
                state=rule_input_state,
                time_step=self._scenario.time_step,
                rng=self._rng,
            )
            rule_proposals: list[ProposedChange] = []
            for rule in self._scenario.rules:
                rule_changes = rule.evaluate(context)
                for index, change in enumerate(rule_changes):
                    rule_proposals.append(
                        ProposedChange(
                            change=change,
                            priority=rule.priority,
                            source_id=rule.rule_id,
                            proposal_index=index,
                        )
                    )

            next_state = resolve_and_apply_changes(
                rule_input_state,
                self._scenario.resources,
                rule_proposals,
                self._scenario.conflict_policy,
                next_tick=next_tick,
                next_elapsed_time=next_elapsed_time,
            )
        except Exception:
            self._rng.setstate(saved_rng_state)
            raise

        self._state = next_state
        for intervention in due_interventions:
            self._pending_interventions.pop(intervention.intervention_id)
            self._executed_intervention_ids.add(intervention.intervention_id)
            admin_data: dict[str, PropertyValue] = {
                "intervention_id": intervention.intervention_id,
                "scheduled_tick": intervention.tick,
                "priority": intervention.priority,
                "change_count": len(intervention.changes),
            }
            for meta_key, meta_value in intervention.metadata.items():
                admin_data[f"meta.{meta_key}"] = meta_value
            self._record_event(
                event_type=EventType.INTERVENTION_EXECUTED,
                tick=next_tick,
                participant_visible=False,
                participant_data={},
                admin_data=admin_data,
            )

        self._record_event(
            event_type=EventType.STEP_COMPLETED,
            tick=next_tick,
            participant_visible=True,
            participant_data={
                "tick": next_tick,
                "elapsed_time": next_elapsed_time,
            },
            admin_data={
                "tick": next_tick,
                "elapsed_time": next_elapsed_time,
                "rule_proposal_count": len(rule_proposals),
                "executed_intervention_count": len(due_interventions),
            },
        )
        self._mint_observation(next_state)
        self._experience_operations.append(
            ExperienceOperation(operation_type=ExperienceOperationType.STEP)
        )
        return self.observe()

    def checkpoint(self) -> SimulationCheckpoint:
        """Create an immutable checkpoint without modifying state or RNG."""
        known = tuple(
            self._observations_by_id[obs_id]
            for obs_id in sorted(self._observations_by_id.keys())
        )
        return SimulationCheckpoint(
            scenario_id=self._scenario.compatibility_id,
            run_id=self._run_id,
            initial_branch_id=self._initial_branch_id,
            branch_id=self._branch_id,
            seed=self._seed,
            rng_state=self._rng.getstate(),
            state=self._state,
            current_observation=self._current_observation,
            known_observations=known,
            action_history=tuple(self._action_history),
            event_history=tuple(self._event_history),
            experience_operations=tuple(self._experience_operations),
            pending_interventions=self.scheduled_interventions(),
            executed_intervention_ids=self.executed_intervention_ids(),
            next_event_sequence=self._next_event_sequence,
            next_participant_sequence=self._next_participant_sequence,
            next_observation_sequence=self._next_observation_sequence,
            next_delivery_sequence=self._next_delivery_sequence,
        )

    def _validate_checkpoint_state(self, state: object) -> StateSnapshot:
        """Validate that a checkpoint StateSnapshot matches this scenario."""
        if not isinstance(state, StateSnapshot):
            raise CheckpointError("checkpoint state must be a StateSnapshot.")
        if isinstance(state.tick, bool) or not isinstance(state.tick, int):
            raise CheckpointError("checkpoint state tick must be an int.")
        if state.tick < 0:
            raise CheckpointError("checkpoint state tick must be non-negative.")
        if (
            isinstance(state.elapsed_time, bool)
            or not isinstance(state.elapsed_time, (int, float))
            or not math.isfinite(float(state.elapsed_time))
            or float(state.elapsed_time) < 0.0
        ):
            raise CheckpointError(
                "checkpoint elapsed_time must be finite and non-negative."
            )
        if set(state.components.keys()) != set(self._scenario.components.keys()):
            raise CheckpointError(
                "checkpoint components do not match scenario components."
            )
        if set(state.resources.keys()) != set(self._scenario.resources.keys()):
            raise CheckpointError(
                "checkpoint resources do not match scenario resources."
            )
        for rid, quantity in state.resources.items():
            if not math.isfinite(quantity):
                raise CheckpointError(f"checkpoint resource {rid!r} is not finite.")
            res_spec = self._scenario.resources[rid]
            if res_spec.min_quantity is not None and quantity < res_spec.min_quantity:
                raise CheckpointError(
                    f"checkpoint resource {rid!r} is below min_quantity."
                )
            if res_spec.max_quantity is not None and quantity > res_spec.max_quantity:
                raise CheckpointError(
                    f"checkpoint resource {rid!r} exceeds max_quantity."
                )
        if state.connections != self._scenario.connections:
            raise CheckpointError(
                "checkpoint connections do not match scenario connections."
            )
        return state

    def restore(
        self,
        checkpoint: SimulationCheckpoint,
        *,
        branch_id: str | None = None,
    ) -> Observation:
        """Restore engine state atomically from a validated checkpoint."""
        if not isinstance(checkpoint, SimulationCheckpoint):
            raise CheckpointError("checkpoint must be a SimulationCheckpoint.")
        if checkpoint.scenario_id != self._scenario.compatibility_id:
            raise CheckpointError(
                "checkpoint scenario_id is incompatible with this engine."
            )
        validated_seed = validate_seed(checkpoint.seed, error_cls=CheckpointError)
        validated_run_id = validate_identifier(
            checkpoint.run_id,
            "checkpoint run_id",
            error_cls=CheckpointError,
        )
        validated_initial_branch_id = validate_identifier(
            checkpoint.initial_branch_id,
            "checkpoint initial_branch_id",
            error_cls=CheckpointError,
        )
        validate_identifier(
            checkpoint.branch_id,
            "checkpoint branch_id",
            error_cls=CheckpointError,
        )
        target_branch_id = (
            validate_identifier(branch_id, "branch_id", error_cls=CheckpointError)
            if branch_id is not None
            else checkpoint.branch_id
        )

        state = self._validate_checkpoint_state(checkpoint.state)

        if not isinstance(checkpoint.rng_state, tuple):
            raise CheckpointError("checkpoint rng_state must be a tuple.")
        probe_rng = random.Random()
        try:
            probe_rng.setstate(checkpoint.rng_state)
        except (TypeError, ValueError) as exc:
            raise CheckpointError("checkpoint rng_state is invalid.") from exc

        for seq_name in (
            "next_event_sequence",
            "next_participant_sequence",
            "next_observation_sequence",
            "next_delivery_sequence",
        ):
            seq_val = getattr(checkpoint, seq_name)
            if isinstance(seq_val, bool) or not isinstance(seq_val, int) or seq_val < 0:
                raise CheckpointError(f"{seq_name} must be a non-negative int.")

        if not isinstance(checkpoint.current_observation, Observation):
            raise CheckpointError("checkpoint current_observation is invalid.")
        expected_obs = self._build_observation(
            state,
            checkpoint.current_observation.observation_id,
        )
        if checkpoint.current_observation != expected_obs:
            raise CheckpointError(
                "checkpoint current_observation does not match state."
            )

        known_obs: dict[str, Observation] = {}
        for obs in checkpoint.known_observations:
            if not isinstance(obs, Observation):
                raise CheckpointError("checkpoint known_observations has invalid item.")
            if obs.observation_id in known_obs:
                raise CheckpointError(
                    f"Duplicate observation_id {obs.observation_id!r} in checkpoint."
                )
            known_obs[obs.observation_id] = obs
        if (
            checkpoint.current_observation.observation_id not in known_obs
            or known_obs[checkpoint.current_observation.observation_id]
            != checkpoint.current_observation
        ):
            raise CheckpointError(
                "checkpoint current_observation is missing from known_observations."
            )
        if checkpoint.next_observation_sequence < len(known_obs):
            raise CheckpointError(
                "checkpoint next_observation_sequence is inconsistent with "
                "known_observations."
            )

        prev_action_tick = 0
        for record in checkpoint.action_history:
            if not isinstance(record, ActionRecord):
                raise CheckpointError("checkpoint action_history has invalid item.")
            if (
                isinstance(record.tick, bool)
                or not isinstance(record.tick, int)
                or record.tick < prev_action_tick
                or record.tick > state.tick
            ):
                raise CheckpointError("checkpoint action_history has invalid tick.")
            prev_action_tick = record.tick

        prev_seq = -1
        expected_p_seq = 0
        seen_event_branches: set[str] = set()
        for event in checkpoint.event_history:
            if not isinstance(event, SimulationEvent):
                raise CheckpointError("checkpoint event_history has invalid item.")
            if (
                isinstance(event.tick, bool)
                or not isinstance(event.tick, int)
                or event.tick < 0
                or event.tick > state.tick
            ):
                raise CheckpointError("checkpoint event has invalid tick.")
            if (
                isinstance(event.sequence_number, bool)
                or not isinstance(event.sequence_number, int)
                or event.sequence_number <= prev_seq
                or event.sequence_number >= checkpoint.next_event_sequence
            ):
                raise CheckpointError("checkpoint event sequence_number is invalid.")
            prev_seq = event.sequence_number
            seen_event_branches.add(event.branch_id)
            if event.participant_visible:
                if event.participant_sequence_number != expected_p_seq:
                    raise CheckpointError(
                        "checkpoint participant_sequence_number is not contiguous."
                    )
                expected_p_seq += 1

        if expected_p_seq != checkpoint.next_participant_sequence:
            raise CheckpointError(
                "checkpoint next_participant_sequence does not match event history."
            )
        if target_branch_id != checkpoint.branch_id and (
            target_branch_id in seen_event_branches
        ):
            raise CheckpointError(
                f"Branch {target_branch_id!r} already exists in event history."
            )

        for operation in checkpoint.experience_operations:
            if not isinstance(operation, ExperienceOperation):
                raise CheckpointError(
                    "checkpoint experience_operations has invalid item."
                )

        executed_ids: set[str] = set()
        for eid in checkpoint.executed_intervention_ids:
            valid_eid = validate_identifier(
                eid,
                "executed_intervention_id",
                error_cls=CheckpointError,
            )
            if valid_eid in executed_ids:
                raise CheckpointError(
                    f"Duplicate executed intervention id {valid_eid!r}."
                )
            executed_ids.add(valid_eid)

        pending: dict[str, ScheduledIntervention] = {}
        for intervention in checkpoint.pending_interventions:
            if not isinstance(intervention, ScheduledIntervention):
                raise CheckpointError(
                    "checkpoint pending_interventions has invalid item."
                )
            if intervention.tick <= state.tick:
                raise CheckpointError(
                    f"Pending intervention {intervention.intervention_id!r} "
                    "tick is not in the future."
                )
            if (
                intervention.intervention_id in pending
                or intervention.intervention_id in executed_ids
            ):
                raise CheckpointError(
                    f"Duplicate intervention id {intervention.intervention_id!r}."
                )
            pending[intervention.intervention_id] = intervention

        restored_ops = list(checkpoint.experience_operations)
        if branch_id is not None and target_branch_id != checkpoint.branch_id:
            restored_ops.append(
                ExperienceOperation(
                    operation_type=ExperienceOperationType.BRANCH,
                    branch_id=target_branch_id,
                )
            )

        self._seed = validated_seed
        self._run_id = validated_run_id
        self._initial_branch_id = validated_initial_branch_id
        self._branch_id = target_branch_id
        self._rng = probe_rng
        self._state = state
        self._current_observation = checkpoint.current_observation
        self._observations_by_id = known_obs
        self._action_history = list(checkpoint.action_history)
        self._event_history = list(checkpoint.event_history)
        self._experience_operations = restored_ops
        self._next_event_sequence = checkpoint.next_event_sequence
        self._next_participant_sequence = checkpoint.next_participant_sequence
        self._next_observation_sequence = checkpoint.next_observation_sequence
        self._next_delivery_sequence = checkpoint.next_delivery_sequence
        self._pending_interventions = pending
        self._executed_intervention_ids = executed_ids
        return self.observe()

    def branch(self, branch_id: str) -> "SimulationEngine":
        """Create an independent engine branch without altering this engine."""
        valid_branch = validate_identifier(
            branch_id,
            "branch_id",
            error_cls=CheckpointError,
        )
        if valid_branch == self._branch_id or any(
            event.branch_id == valid_branch for event in self._event_history
        ):
            raise CheckpointError(
                f"Branch {valid_branch!r} is not distinct from existing branches."
            )
        cp = self.checkpoint()
        branched = SimulationEngine(
            self._scenario,
            seed=self._seed,
            run_id=self._run_id,
            branch_id=self._initial_branch_id,
        )
        branched.restore(cp, branch_id=valid_branch)
        return branched

    def replay(
        self,
        seed: int,
        action_history: Sequence[ActionRecord],
        total_ticks: int | None = None,
        *,
        interventions: Sequence[ScheduledIntervention] = (),
        run_id: str | None = None,
        branch_id: str | None = None,
    ) -> Observation:
        """Replay physical state from seed, accepted actions, and interventions."""
        validated_seed = validate_seed(seed, error_cls=ReplayError)
        target_run_id = (
            validate_identifier(run_id, "run_id", error_cls=ReplayError)
            if run_id is not None
            else _allocate_run_id(exclude=self._run_id)
        )
        target_branch_id = (
            validate_identifier(branch_id, "branch_id", error_cls=ReplayError)
            if branch_id is not None
            else self._branch_id
        )

        prev_tick = 0
        for record in action_history:
            if not isinstance(record, ActionRecord):
                raise ReplayError(
                    "action_history items must be ActionRecord instances."
                )
            if isinstance(record.tick, bool) or not isinstance(record.tick, int):
                raise ReplayError("ActionRecord tick must be an int.")
            if record.tick < 0:
                raise ReplayError("ActionRecord tick must be non-negative.")
            if record.tick < prev_tick:
                raise ReplayError("ActionRecord ticks must be non-decreasing.")
            prev_tick = record.tick

        seen_interventions: set[str] = set()
        max_intervention_tick = 0
        for intervention in interventions:
            if not isinstance(intervention, ScheduledIntervention):
                raise ReplayError(
                    "interventions items must be ScheduledIntervention instances."
                )
            if intervention.intervention_id in seen_interventions:
                raise ReplayError(
                    f"Duplicate intervention {intervention.intervention_id!r}."
                )
            seen_interventions.add(intervention.intervention_id)
            max_intervention_tick = max(max_intervention_tick, intervention.tick)

        max_action_tick = action_history[-1].tick if action_history else 0
        if total_ticks is not None:
            if isinstance(total_ticks, bool) or not isinstance(total_ticks, int):
                raise ReplayError("total_ticks must be an int.")
            if total_ticks < 0:
                raise ReplayError("total_ticks must be non-negative.")
            if action_history and total_ticks < max_action_tick:
                raise ReplayError(
                    "total_ticks must be greater than or equal to the last action tick."
                )
            target_ticks = total_ticks
        else:
            target_ticks = max(max_action_tick, max_intervention_tick, 0)

        self._initialize_run(
            validated_seed,
            run_id=target_run_id,
            branch_id=target_branch_id,
        )
        for intervention in interventions:
            try:
                self.schedule_intervention(intervention)
            except InterventionError as exc:
                raise ReplayError(str(exc)) from exc

        record_index = 0
        record_count = len(action_history)
        for current_tick in range(target_ticks + 1):
            while (
                record_index < record_count
                and action_history[record_index].tick == current_tick
            ):
                record = action_history[record_index]
                result = self.act(record.action)
                if not result.accepted:
                    last_event = self._event_history[-1]
                    diagnostic = str(
                        last_event.admin_data.get("diagnostic_reason", result.reason)
                    )
                    raise ReplayError(
                        f"Replay rejected action {record.action.action_name!r} on "
                        f"{record.action.component_id!r} at tick {current_tick}: "
                        f"{diagnostic}"
                    )
                record_index += 1
            if current_tick < target_ticks:
                self.step()

        return self.observe()

    def replay_experience(self, trace: ExperienceTrace) -> ExperienceReplayResult:
        """Replay a complete ExperienceTrace in exact original operation order."""
        if not isinstance(trace, ExperienceTrace):
            raise ReplayError("trace must be an ExperienceTrace instance.")
        if trace.scenario_id != self._scenario.compatibility_id:
            raise ReplayError("trace scenario_id is incompatible with this engine.")
        validated_seed = validate_seed(trace.seed, error_cls=ReplayError)
        validated_run_id = validate_identifier(
            trace.run_id,
            "run_id",
            error_cls=ReplayError,
        )
        validated_initial_branch = validate_identifier(
            trace.initial_branch_id,
            "initial_branch_id",
            error_cls=ReplayError,
        )
        validated_final_branch = validate_identifier(
            trace.branch_id,
            "branch_id",
            error_cls=ReplayError,
        )
        for operation in trace.operations:
            if not isinstance(operation, ExperienceOperation):
                raise ReplayError(
                    "trace operations must be ExperienceOperation instances."
                )

        self._initialize_run(
            validated_seed,
            run_id=validated_run_id,
            branch_id=validated_initial_branch,
        )

        action_results: list[ActionResult] = []
        delivered_observations: list[Observation] = []
        for operation in trace.operations:
            op_type = operation.operation_type
            if op_type is ExperienceOperationType.ACT:
                assert operation.action is not None
                action_results.append(self.act(operation.action))
            elif op_type is ExperienceOperationType.STEP:
                self.step()
            elif op_type is ExperienceOperationType.DELIVER_OBSERVATION:
                try:
                    delivered_observations.append(
                        self.deliver_observation(
                            new_observation=operation.new_observation,
                            observation_id=operation.observation_id,
                        )
                    )
                except ValueError as exc:
                    raise ReplayError(str(exc)) from exc
            elif op_type is ExperienceOperationType.SCHEDULE_INTERVENTION:
                assert operation.intervention is not None
                try:
                    self.schedule_intervention(operation.intervention)
                except InterventionError as exc:
                    raise ReplayError(str(exc)) from exc
            elif op_type is ExperienceOperationType.BRANCH:
                assert operation.branch_id is not None
                if operation.branch_id == self._branch_id or any(
                    event.branch_id == operation.branch_id
                    for event in self._event_history
                ):
                    raise ReplayError(
                        f"Branch {operation.branch_id!r} collides during replay."
                    )
                self._branch_id = operation.branch_id
                self._experience_operations.append(operation)

        if self._branch_id != validated_final_branch:
            raise ReplayError(
                f"Replay ended on branch {self._branch_id!r}; expected "
                f"{validated_final_branch!r}."
            )

        return ExperienceReplayResult(
            final_observation=self.observe(),
            action_results=tuple(action_results),
            delivered_observations=tuple(delivered_observations),
        )
