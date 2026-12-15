"""Configurable experiment protocol, context, budget, and evaluation schemas."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class ContextPolicy(StrEnum):
    """Participant conversation context management mode."""

    FULL = "full"
    BOUNDED = "bounded"
    STATELESS = "stateless"


class PausePolicy(StrEnum):
    """Behavior when pausing while an inference request is active."""

    FINISH_CURRENT_INFERENCE = "finish_current_inference"
    CANCEL_CURRENT_INFERENCE = "cancel_current_inference"


class ExperimentPhase(StrEnum):
    """Distinguishes learning runs from isolated evaluation runs."""

    LEARNING = "learning"
    EVALUATION = "evaluation"


class ExperimentStatus(StrEnum):
    """Lifecycle states of an experiment run."""

    CREATED = "created"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    STOPPED = "stopped"
    BUDGET_EXHAUSTED = "budget_exhausted"
    FAILED = "failed"


class PredictionFeedbackPolicy(StrEnum):
    """Policy controlling delivery of past resolved predictions in prompts."""

    DISABLED = "disabled"
    RESOLVED_OUTCOMES = "resolved_outcomes"


class RetryPolicy(BaseModel):
    """Explicit retry limits for invalid or failed participant responses."""

    max_retries: int = Field(default=1, ge=0, le=5)


class ContextConfig(BaseModel):
    """Explicit participant context configuration."""

    policy: ContextPolicy = ContextPolicy.BOUNDED
    max_turns: int = Field(default=6, ge=1)
    include_operating_manual: bool = True
    context_window_tokens: int | None = Field(default=None, ge=256)
    strict_integrity: bool = False


class ExperimentBudget(BaseModel):
    """Configurable resource limits for an experiment run."""

    max_ticks: int | None = Field(default=30, ge=1)
    max_actions: int | None = Field(default=30, ge=0)
    max_inference_requests: int | None = Field(default=60, ge=1)
    max_input_tokens: int | None = Field(default=None, ge=1)
    max_output_tokens: int | None = Field(default=None, ge=1)
    max_reasoning_tokens: int | None = Field(default=None, ge=1)
    max_total_tokens: int | None = Field(default=None, ge=1)
    max_execution_seconds: float | None = Field(default=None, gt=0.0)


class BudgetUsage(BaseModel):
    """Tracked budget consumption; last_context_chars is diagnostic only."""

    ticks: int = 0
    actions: int = 0
    inference_requests: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    answer_tokens: int = 0
    total_tokens: int = 0
    last_context_chars: int = 0
    journal_entries: int = 0
    journal_chars: int = 0
    estimated_journal_tokens: int = 0
    execution_seconds: float = 0.0


class EvaluationTarget(BaseModel):
    """Externally defined prediction target evaluated independently of model choice."""

    target_id: str = Field(min_length=1)
    component_id: str = Field(min_length=1)
    property_name: str = Field(min_length=1)
    unit: str = ""
    kind: Literal["numerical", "directional", "categorical"]
    horizon_ticks: int = Field(default=1, ge=1)
    tolerance: float | None = Field(default=None, ge=0.0)
    mandatory: bool = True


class EvaluationConfig(BaseModel):
    """Evaluation isolation and external target configuration."""

    phase: ExperimentPhase = ExperimentPhase.LEARNING
    disable_context_writes: bool = False
    targets: tuple[EvaluationTarget, ...] = ()

    @model_validator(mode="after")
    def _validate_unique_target_ids(self) -> "EvaluationConfig":
        """Reject duplicate target identifiers in evaluation configuration."""
        seen: set[str] = set()
        for target in self.targets:
            if target.target_id in seen:
                raise ValueError(
                    f"Duplicate evaluation target_id {target.target_id!r}."
                )
            seen.add(target.target_id)
        return self


class ExperimentProtocolConfig(BaseModel):
    """Complete configurable protocol for running cognitive experiments."""

    protocol_id: str = "odyssey_cognitive_v1"
    protocol_version: str = "2.0.0"
    prompt_id: str = "p0"
    enable_hypothesis: bool = True
    enable_prediction: bool = True
    enable_action: bool = True
    enable_post_outcome_revision: bool = False
    prediction_feedback: PredictionFeedbackPolicy = PredictionFeedbackPolicy.DISABLED
    output_mode: Literal["auto", "native_json_schema", "prompt_json"] = "auto"
    tick_delay_s: float = Field(default=0.0, ge=0.0)
    pause_policy: PausePolicy = PausePolicy.FINISH_CURRENT_INFERENCE
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)
    context: ContextConfig = Field(default_factory=ContextConfig)
    budget: ExperimentBudget = Field(default_factory=ExperimentBudget)
    evaluation: EvaluationConfig = Field(default_factory=EvaluationConfig)
