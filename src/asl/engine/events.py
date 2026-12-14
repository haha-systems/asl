"""Structured events, scheduled interventions, experience traces, and checkpoints."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType

from asl.engine.changes import (
    AddComponentPropertyDelta,
    AddInternalStateDelta,
    AddResourceDelta,
    SetComponentProperty,
    SetInternalState,
    SetOperatingState,
    SetResourceQuantity,
    StateChange,
)
from asl.engine.errors import InterventionError
from asl.engine.types import (
    Action,
    ActionRecord,
    ActionResult,
    Observation,
    PropertyValue,
    StateSnapshot,
    freeze_property_map,
    validate_identifier,
)

_EMPTY_PROPERTIES: Mapping[str, PropertyValue] = MappingProxyType({})
_STATE_CHANGE_TYPES: tuple[type[object], ...] = (
    SetComponentProperty,
    AddComponentPropertyDelta,
    SetInternalState,
    AddInternalStateDelta,
    SetOperatingState,
    AddResourceDelta,
    SetResourceQuantity,
)


class EventType(Enum):
    """Canonical event types recorded by the simulation engine."""

    SIMULATION_INITIALIZED = "simulation_initialized"
    ACTION_ACCEPTED = "action_accepted"
    ACTION_REJECTED = "action_rejected"
    INTERVENTION_EXECUTED = "intervention_executed"
    STEP_COMPLETED = "step_completed"
    OBSERVATION_DELIVERED = "observation_delivered"


@dataclass(frozen=True, slots=True)
class ParticipantEvent:
    """Participant-visible simulation event without hidden ground-truth data."""

    event_id: str
    tick: int
    sequence_number: int
    event_type: EventType
    data: Mapping[str, PropertyValue]

    def __post_init__(self) -> None:
        """Validate identifiers and freeze participant event data."""
        object.__setattr__(
            self,
            "event_id",
            validate_identifier(self.event_id, "event_id"),
        )
        object.__setattr__(
            self,
            "data",
            freeze_property_map(self.data, "data"),
        )


@dataclass(frozen=True, slots=True)
class SimulationEvent:
    """Ordered administrative event recorded during simulation execution."""

    event_id: str
    branch_id: str
    tick: int
    sequence_number: int
    event_type: EventType
    participant_visible: bool
    participant_event_id: str | None
    participant_sequence_number: int | None
    participant_data: Mapping[str, PropertyValue] = field(
        default_factory=lambda: _EMPTY_PROPERTIES
    )
    admin_data: Mapping[str, PropertyValue] = field(
        default_factory=lambda: _EMPTY_PROPERTIES
    )

    def __post_init__(self) -> None:
        """Validate identifiers and freeze event payloads."""
        object.__setattr__(
            self,
            "event_id",
            validate_identifier(self.event_id, "event_id"),
        )
        object.__setattr__(
            self,
            "branch_id",
            validate_identifier(self.branch_id, "branch_id"),
        )
        if self.participant_visible:
            object.__setattr__(
                self,
                "participant_event_id",
                validate_identifier(
                    self.participant_event_id,
                    "participant_event_id",
                ),
            )
            if (
                isinstance(self.participant_sequence_number, bool)
                or not isinstance(self.participant_sequence_number, int)
                or self.participant_sequence_number < 0
            ):
                raise ValueError(
                    "participant_sequence_number must be a non-negative int."
                )
        object.__setattr__(
            self,
            "participant_data",
            freeze_property_map(self.participant_data, "participant_data"),
        )
        object.__setattr__(
            self,
            "admin_data",
            freeze_property_map(self.admin_data, "admin_data"),
        )

    def to_participant_event(self) -> ParticipantEvent | None:
        """Project this event to ParticipantEvent if visible, else return None."""
        if not self.participant_visible:
            return None
        assert self.participant_event_id is not None
        assert self.participant_sequence_number is not None
        return ParticipantEvent(
            event_id=self.participant_event_id,
            tick=self.tick,
            sequence_number=self.participant_sequence_number,
            event_type=self.event_type,
            data=self.participant_data,
        )


@dataclass(frozen=True, slots=True)
class ScheduledIntervention:
    """External state intervention scheduled for execution at one future tick."""

    intervention_id: str
    tick: int
    priority: int
    changes: Sequence[StateChange]
    metadata: Mapping[str, PropertyValue] = field(
        default_factory=lambda: _EMPTY_PROPERTIES
    )

    def __post_init__(self) -> None:
        """Validate intervention fields and freeze changes and metadata."""
        object.__setattr__(
            self,
            "intervention_id",
            validate_identifier(
                self.intervention_id,
                "intervention_id",
                error_cls=InterventionError,
            ),
        )
        if isinstance(self.tick, bool) or not isinstance(self.tick, int):
            raise InterventionError("intervention tick must be an int.")
        if self.tick < 1:
            raise InterventionError("intervention tick must be at least 1.")
        if isinstance(self.priority, bool) or not isinstance(self.priority, int):
            raise InterventionError("intervention priority must be an int.")
        if isinstance(self.changes, (str, bytes)) or not isinstance(
            self.changes, Sequence
        ):
            raise InterventionError("changes must be a sequence of StateChange.")
        frozen_changes = tuple(self.changes)
        if not frozen_changes:
            raise InterventionError("intervention must contain at least one change.")
        for change in frozen_changes:
            if not isinstance(change, _STATE_CHANGE_TYPES):
                raise InterventionError(
                    f"Invalid intervention change type: {type(change).__name__}."
                )
        object.__setattr__(self, "changes", frozen_changes)
        object.__setattr__(
            self,
            "metadata",
            freeze_property_map(
                self.metadata,
                "metadata",
                error_cls=InterventionError,
            ),
        )


class ExperienceOperationType(Enum):
    """Canonical operation kinds recorded in an ExperienceTrace."""

    ACT = "act"
    STEP = "step"
    DELIVER_OBSERVATION = "deliver_observation"
    SCHEDULE_INTERVENTION = "schedule_intervention"
    BRANCH = "branch"


@dataclass(frozen=True, slots=True)
class ExperienceOperation:
    """Complete input record for one operation during an experience."""

    operation_type: ExperienceOperationType
    action: Action | None = None
    intervention: ScheduledIntervention | None = None
    new_observation: bool = False
    observation_id: str | None = None
    branch_id: str | None = None

    def __post_init__(self) -> None:
        """Validate that the operation payload matches its operation_type."""
        if not isinstance(self.operation_type, ExperienceOperationType):
            raise ValueError("operation_type must be an ExperienceOperationType.")
        if not isinstance(self.new_observation, bool):
            raise ValueError("new_observation must be a bool.")

        if self.operation_type is ExperienceOperationType.ACT:
            if not isinstance(self.action, Action):
                raise ValueError("ACT operation requires an Action.")
        elif self.operation_type is ExperienceOperationType.SCHEDULE_INTERVENTION:
            if not isinstance(self.intervention, ScheduledIntervention):
                raise ValueError(
                    "SCHEDULE_INTERVENTION operation requires a ScheduledIntervention."
                )
        elif self.operation_type is ExperienceOperationType.BRANCH:
            object.__setattr__(
                self,
                "branch_id",
                validate_identifier(self.branch_id, "branch_id"),
            )
        elif self.operation_type is ExperienceOperationType.DELIVER_OBSERVATION:
            if self.new_observation and self.observation_id is not None:
                raise ValueError(
                    "DELIVER_OBSERVATION cannot set both new_observation and "
                    "observation_id."
                )
            if self.observation_id is not None:
                object.__setattr__(
                    self,
                    "observation_id",
                    validate_identifier(self.observation_id, "observation_id"),
                )


@dataclass(frozen=True, slots=True)
class ExperienceTrace:
    """Complete ordered input trace needed for exact experience replay."""

    scenario_id: str
    run_id: str
    initial_branch_id: str
    branch_id: str
    seed: int
    operations: tuple[ExperienceOperation, ...]


@dataclass(frozen=True, slots=True)
class ExperienceReplayResult:
    """Outputs produced by replaying an ExperienceTrace."""

    final_observation: Observation
    action_results: tuple[ActionResult, ...]
    delivered_observations: tuple[Observation, ...]


@dataclass(frozen=True, slots=True)
class SimulationCheckpoint:
    """Immutable snapshot of all engine state needed to resume execution."""

    scenario_id: str
    run_id: str
    initial_branch_id: str
    branch_id: str
    seed: int
    rng_state: tuple[object, ...]
    state: StateSnapshot
    current_observation: Observation
    known_observations: tuple[Observation, ...]
    action_history: tuple[ActionRecord, ...]
    event_history: tuple[SimulationEvent, ...]
    experience_operations: tuple[ExperienceOperation, ...]
    pending_interventions: tuple[ScheduledIntervention, ...]
    executed_intervention_ids: tuple[str, ...]
    next_event_sequence: int
    next_participant_sequence: int
    next_observation_sequence: int
    next_delivery_sequence: int
