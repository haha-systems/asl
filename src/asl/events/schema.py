"""Pydantic schemas for append-only experiment event logs."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

EVENT_SCHEMA_VERSION: str = "1.0.0"


class ExperimentEventType(StrEnum):
    """Canonical experiment event types for live console and offline logs."""

    # Experiment lifecycle
    EXPERIMENT_CREATED = "experiment_created"
    EXPERIMENT_STARTED = "experiment_started"
    EXPERIMENT_PAUSED = "experiment_paused"
    EXPERIMENT_RESUMED = "experiment_resumed"
    EXPERIMENT_STOPPED = "experiment_stopped"
    EXPERIMENT_COMPLETED = "experiment_completed"
    EXPERIMENT_FAILED = "experiment_failed"
    EXPERIMENT_BUDGET_EXHAUSTED = "experiment_budget_exhausted"

    # Simulation and observations
    SIMULATION_STATE_UPDATED = "simulation_state_updated"
    OBSERVATION_CREATED = "observation_created"
    OBSERVATION_DELIVERED = "observation_delivered"

    # Inference lifecycle
    INFERENCE_REQUESTED = "inference_requested"
    INFERENCE_CHUNK = "inference_chunk"
    INFERENCE_COMPLETED = "inference_completed"
    INFERENCE_FAILED = "inference_failed"

    # Participant cognition and actions
    PARTICIPANT_HYPOTHESIS = "participant_hypothesis"
    PARTICIPANT_PREDICTION = "participant_prediction"
    PARTICIPANT_DECISION = "participant_decision"
    PARTICIPANT_BELIEF_REVISION = "participant_belief_revision"
    PARTICIPANT_JOURNAL_ENTRY = "participant_journal_entry"
    PARTICIPANT_PARSE_FAILED = "participant_parse_failed"
    ACTION_VALIDATED = "action_validated"
    ACTION_EXECUTED = "action_executed"
    ACTION_REJECTED = "action_rejected"
    PREDICTION_EVALUATED = "prediction_evaluated"

    # Researcher interventions, faults, checkpoints, budgets
    RESEARCHER_INTERVENTION = "researcher_intervention"
    EQUIPMENT_FAILURE = "equipment_failure"
    EQUIPMENT_RECOVERY = "equipment_recovery"
    CHECKPOINT_CREATED = "checkpoint_created"
    BRANCH_CREATED = "branch_created"
    BUDGET_CONSUMED = "budget_consumed"
    CONTEXT_INTEGRITY_WARNING = "context_integrity_warning"

    # Reserved extension event types (not emitted during baseline experiments)
    GRAPH_RETRIEVAL = "graph_retrieval"
    GRAPH_MODIFICATION = "graph_modification"
    NEURAL_INTERVENTION = "neural_intervention"
    ACTIVATION_MEASUREMENT = "activation_measurement"


class EventSource(StrEnum):
    """Component that produced an experiment event."""

    ENGINE = "engine"
    RUNNER = "runner"
    PARTICIPANT = "participant"
    INFERENCE = "inference"
    RESEARCHER = "researcher"
    EVALUATOR = "evaluator"


class EventVisibility(StrEnum):
    """Audience visibility classification for an experiment event."""

    PARTICIPANT = "participant"
    RESEARCHER = "researcher"
    SYSTEM = "system"


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).isoformat()


def new_event_id() -> str:
    """Return a unique UUID4 event identifier."""
    return str(uuid4())


class ExperimentEvent(BaseModel):
    """Structured append-only event record shared across runner, store, and UI."""

    model_config = ConfigDict(frozen=True)

    schema_version: str = EVENT_SCHEMA_VERSION
    event_id: str = Field(default_factory=new_event_id)
    run_id: str
    branch_id: str = "main"
    sequence_number: int
    timestamp_utc: str = Field(default_factory=utc_now_iso)
    tick: int | None = None
    event_type: ExperimentEventType
    source: EventSource
    visibility: EventVisibility
    correlation_id: str | None = None
    causation_id: str | None = None
    component_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
