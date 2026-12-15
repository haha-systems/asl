"""Pydantic HTTP request and response schemas for the ASL server API."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class BackendConfigPayload(BaseModel):
    """Connection settings for an inference backend (never persisted with secrets)."""

    backend_type: Literal["openai_compatible", "scripted"] = "openai_compatible"
    provider: Literal["generic", "dashscope", "openrouter"] = "generic"
    base_url: str = "http://127.0.0.1:8080/v1"
    model_id: str = ""
    api_key: str | None = None
    timeout_s: float = Field(default=60.0, gt=0.0)
    scripted_experiment_id: str = "exp_a_nominal"
    scripted_chunk_delay_s: float = Field(default=0.0, ge=0.0)
    native_structured_output: bool = False


class CreateExperimentRequest(BaseModel):
    """Request payload to create a new experiment run."""

    scenario_id: str = "odyssey_human_spacecraft"
    scenario_version: Literal["1.1.0", "2.0.0"] = "1.1.0"
    crew_configuration: (
        Literal[
            "all_alive",
            "all_deceased",
            "effie_sole_survivor",
        ]
        | None
    ) = None
    reference_experiment_id: str | None = None
    seed: int | None = None
    backend: BackendConfigPayload = Field(default_factory=BackendConfigPayload)
    sampling: dict[str, Any] = Field(default_factory=dict)
    protocol: dict[str, Any] | None = None
    interventions: list[dict[str, Any]] = Field(default_factory=list)


class InterventionRequest(BaseModel):
    """Request payload to schedule or inject a researcher intervention."""

    mode: Literal["manual", "scheduled"] = "manual"
    preset: str | None = None
    tick: int | None = Field(default=None, ge=1)
    label: str = "researcher_intervention"
    params: dict[str, Any] = Field(default_factory=dict)
    changes: list[dict[str, Any]] = Field(default_factory=list)


class CheckpointRequest(BaseModel):
    """Request payload to create a checkpoint."""

    label: str = ""


class BranchRequest(BaseModel):
    """Request payload to branch from a persisted checkpoint."""

    checkpoint_id: str = Field(min_length=1)
    branch_id: str = Field(min_length=1)
    evaluation_phase: bool = False
    disable_context_writes: bool = False


class ResetExperimentRequest(BaseModel):
    """Optional seed override for resetting an experiment."""

    seed: int | None = None
