"""Deterministic simulation engine, participant view, and inspector."""

import random
from collections.abc import Callable, Sequence
from typing import Protocol, runtime_checkable

from asl.engine.changes import (
    ConflictPolicy,
    ProposedChange,
    resolve_and_apply_changes,
)
from asl.engine.errors import ReplayError
from asl.engine.rules import ActionContext, RuleContext, RuleMetadata
from asl.engine.scenario import ScenarioDefinition
from asl.engine.types import (
    Action,
    ActionRecord,
    ActionResult,
    ComponentObservation,
    ComponentState,
    Observation,
    PropertyValue,
    StateSnapshot,
    validate_seed,
)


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
    """Read-only evaluation interface for ground-truth inspection."""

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

    def seed(self) -> int:
        """Return the active random seed."""
        return self._engine.seed

    def time_step(self) -> float:
        """Return the configured simulation time step."""
        return self._engine.time_step


class SimulationEngine:
    """Deterministic, headless simulation engine for ASL scenarios."""

    def __init__(self, scenario: ScenarioDefinition, seed: int = 0) -> None:
        """Initialize the simulation engine from a validated scenario and seed."""
        self._scenario: ScenarioDefinition = scenario
        self._seed: int = 0
        self._rng: random.Random = random.Random()
        self._state: StateSnapshot
        self._action_history: list[ActionRecord] = []
        self.reset(seed)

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

    def participant_interface(self) -> SimulationParticipantView:
        """Return a restricted participant view with no ground-truth access."""
        return SimulationParticipantView(
            reset_fn=self.reset,
            observe_fn=self.observe,
            act_fn=self.act,
            step_fn=self.step,
        )

    def ground_truth_inspector(self) -> GroundTruthInspector:
        """Return a read-only ground-truth inspector for evaluation."""
        return GroundTruthInspector(self)

    def reset(self, seed: int) -> Observation:
        """Restore initial scenario state and reset the simulation RNG."""
        validated_seed = validate_seed(seed)
        self._seed = validated_seed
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
        return self.observe()

    def observe(self) -> Observation:
        """Return permitted observations without altering simulation state."""
        spec = self._scenario.observation_spec
        observed_components: dict[str, ComponentObservation] = {}
        for cid, comp_spec in spec.components.items():
            component = self._state.components[cid]
            visible_props: dict[str, PropertyValue] = {
                prop_name: component.properties[prop_name]
                for prop_name in comp_spec.observable_properties
            }
            observed_components[cid] = ComponentObservation(
                component_id=component.component_id,
                component_type=component.component_type,
                operating_state=(
                    component.operating_state
                    if comp_spec.expose_operating_state
                    else None
                ),
                properties=visible_props,
                supported_actions=(
                    component.supported_actions
                    if comp_spec.expose_supported_actions
                    else ()
                ),
            )

        observed_resources: dict[str, float] = {
            rid: self._state.resources[rid] for rid in spec.observable_resources
        }

        return Observation(
            tick=self._state.tick,
            elapsed_time=self._state.elapsed_time,
            components=observed_components,
            resources=observed_resources,
        )

    def act(self, action: Action) -> ActionResult:
        """Validate and apply an action atomically at the current tick."""
        current_state = self._state
        if action.component_id not in current_state.components:
            return ActionResult(
                accepted=False,
                tick=current_state.tick,
                reason=f"Unknown component {action.component_id!r}.",
            )

        component = current_state.components[action.component_id]
        if action.action_name not in component.supported_actions:
            return ActionResult(
                accepted=False,
                tick=current_state.tick,
                reason=(
                    f"Component {action.component_id!r} does not support "
                    f"action {action.action_name!r}."
                ),
            )

        handler = self._scenario.action_handlers.get(
            (component.component_type, action.action_name)
        )
        if handler is None:
            handler = self._scenario.action_handlers.get((None, action.action_name))
        if handler is None:
            return ActionResult(
                accepted=False,
                tick=current_state.tick,
                reason=f"No handler registered for action {action.action_name!r}.",
            )

        rejection_reason = handler.validate(current_state, action)
        if rejection_reason is not None:
            return ActionResult(
                accepted=False,
                tick=current_state.tick,
                reason=rejection_reason,
            )

        saved_rng_state = self._rng.getstate()
        try:
            context = ActionContext(
                state=current_state,
                time_step=self._scenario.time_step,
                rng=self._rng,
            )
            changes = handler.execute(context, action)
            source_id = f"action:{action.component_id}:{action.action_name}"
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
        self._action_history.append(ActionRecord(tick=next_state.tick, action=action))
        return ActionResult(accepted=True, tick=next_state.tick)

    def step(self) -> Observation:
        """Advance the simulation by one tick using deterministic rule resolution."""
        current_state = self._state
        saved_rng_state = self._rng.getstate()
        try:
            context = RuleContext(
                state=current_state,
                time_step=self._scenario.time_step,
                rng=self._rng,
            )
            proposals: list[ProposedChange] = []
            for rule in self._scenario.rules:
                rule_changes = rule.evaluate(context)
                for index, change in enumerate(rule_changes):
                    proposals.append(
                        ProposedChange(
                            change=change,
                            priority=rule.priority,
                            source_id=rule.rule_id,
                            proposal_index=index,
                        )
                    )

            next_tick = current_state.tick + 1
            next_elapsed_time = next_tick * self._scenario.time_step
            next_state = resolve_and_apply_changes(
                current_state,
                self._scenario.resources,
                proposals,
                self._scenario.conflict_policy,
                next_tick=next_tick,
                next_elapsed_time=next_elapsed_time,
            )
        except Exception:
            self._rng.setstate(saved_rng_state)
            raise

        self._state = next_state
        return self.observe()

    def replay(
        self,
        seed: int,
        action_history: Sequence[ActionRecord],
        total_ticks: int | None = None,
    ) -> Observation:
        """Replay a seed and recorded action history deterministically."""
        validated_seed = validate_seed(seed, error_cls=ReplayError)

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

        if total_ticks is not None:
            if isinstance(total_ticks, bool) or not isinstance(total_ticks, int):
                raise ReplayError("total_ticks must be an int.")
            if total_ticks < 0:
                raise ReplayError("total_ticks must be non-negative.")
            if action_history and total_ticks < action_history[-1].tick:
                raise ReplayError(
                    "total_ticks must be greater than or equal to the last action tick."
                )
            target_ticks = total_ticks
        else:
            target_ticks = action_history[-1].tick if action_history else 0

        self.reset(validated_seed)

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
                    raise ReplayError(
                        f"Replay rejected action {record.action.action_name!r} on "
                        f"{record.action.component_id!r} at tick {current_tick}: "
                        f"{result.reason}"
                    )
                record_index += 1
            if current_tick < target_ticks:
                self.step()

        return self.observe()
