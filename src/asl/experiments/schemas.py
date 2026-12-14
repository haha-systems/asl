"""Participant response schemas, strict JSON parser, and prompt builders."""

import json
import math
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from asl.engine import Observation
from asl.experiments.protocol import EvaluationTarget, ExperimentProtocolConfig
from asl.scenarios.human.manual import ManualRecord


class PredictionSpec(BaseModel):
    """Model-reported prediction about a future observable quantity."""

    component_id: str = Field(min_length=1)
    property_name: str = Field(min_length=1)
    kind: Literal["numerical", "directional", "categorical"]
    expected_value: float | int | str | bool
    horizon_ticks: int = Field(default=1, ge=1)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    target_id: str | None = None

    @field_validator("expected_value")
    @classmethod
    def _validate_expected(
        cls,
        value: float | int | str | bool,
    ) -> float | int | str | bool:
        """Reject non-finite floating-point predictions."""
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("expected_value must be finite.")
        return value


class RequestedAction(BaseModel):
    """Model-requested spacecraft component command."""

    component_id: str = Field(min_length=1)
    action_name: str = Field(min_length=1)
    parameters: dict[str, bool | int | float | str] = Field(default_factory=dict)

    @field_validator("parameters")
    @classmethod
    def _validate_parameters(
        cls,
        params: dict[str, bool | int | float | str],
    ) -> dict[str, bool | int | float | str]:
        """Reject non-finite float parameters without coercing invalid values."""
        for key, val in params.items():
            if not key.strip():
                raise ValueError("Parameter names must be non-empty.")
            if isinstance(val, float) and not math.isfinite(val):
                raise ValueError(f"Parameter {key!r} must be finite.")
        return params


class ParticipantResponse(BaseModel):
    """Structured participant cognition and decision output."""

    observations_acknowledged: list[str] = Field(default_factory=list)
    hypotheses: list[str] = Field(default_factory=list)
    reported_rationale: str = ""
    predictions: list[PredictionSpec] = Field(default_factory=list)
    uncertainty: str | float | None = None
    requested_action: RequestedAction | None = None
    belief_revisions: list[str] = Field(default_factory=list)
    abstain: bool = False


def _extract_json_text(raw_text: str) -> str:
    """Extract JSON object text from raw model output or fenced code block."""
    stripped = raw_text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2 and lines[0].startswith("```"):
            end_idx = len(lines)
            for idx in range(1, len(lines)):
                if lines[idx].strip() == "```":
                    end_idx = idx
                    break
            return "\n".join(lines[1:end_idx]).strip()
    return stripped


def parse_participant_response(
    raw_text: str,
) -> tuple[ParticipantResponse | None, str | None]:
    """Parse and validate raw model output without silently repairing errors."""
    candidate = _extract_json_text(raw_text)
    if not candidate:
        return None, "Model returned empty response."
    try:
        parsed_obj = json.loads(candidate)
    except ValueError as exc:
        return None, f"Invalid JSON response: {exc}"

    if not isinstance(parsed_obj, dict):
        return None, "Participant response JSON must be an object."

    try:
        response = ParticipantResponse.model_validate(parsed_obj)
    except ValidationError as exc:
        return None, f"Schema validation failed: {exc}"

    if response.abstain and response.requested_action is not None:
        return (
            None,
            "Invalid response: cannot set abstain=true and requested_action.",
        )

    return response, None


def build_participant_system_instructions(
    protocol: ExperimentProtocolConfig,
    manual_records: Sequence[ManualRecord] = (),
) -> str:
    """Build system instructions using only participant-permitted manual records."""
    sections: list[str] = [
        "You are an autonomous spacecraft operator interacting with a simulation.",
        "Respond with one JSON object only. Do not invent unavailable telemetry.",
        "Valid JSON fields:",
        (
            "- observations_acknowledged: list of observation IDs or key findings\n"
            "- hypotheses: list of concise current hypotheses\n"
            "- reported_rationale: concise explanation for your decision\n"
            "- predictions: list of {component_id, property_name, kind "
            "('numerical'|'directional'|'categorical'), expected_value, "
            "horizon_ticks, confidence (0.0-1.0), target_id}\n"
            "- uncertainty: string or number describing uncertainty\n"
            "- requested_action: null or {component_id, action_name, parameters}\n"
            "- belief_revisions: list of updated beliefs when evidence conflicts\n"
            "- abstain: boolean (true when abstaining with requested_action=null)"
        ),
        (
            f"Protocol flags: hypothesis={protocol.enable_hypothesis}, "
            f"prediction={protocol.enable_prediction}, action={protocol.enable_action}."
        ),
    ]
    if protocol.context.include_operating_manual and manual_records:
        sections.append("Spacecraft Operating Manual:")
        for rec in manual_records:
            sections.append(f"[{rec.record_id}] {rec.title}: {rec.content}")
    return "\n\n".join(sections)


def format_observation_prompt(
    observation: Observation,
    *,
    evaluation_targets: Sequence[EvaluationTarget] = (),
    last_action_outcome: str | None = None,
    retry_feedback: str | None = None,
) -> str:
    """Serialize only permitted Observation fields into a participant user prompt."""
    visible_payload: dict[str, object] = {
        "observation_id": observation.observation_id,
        "tick": observation.tick,
        "elapsed_time_s": observation.elapsed_time,
        "components": {
            key: {
                "component_id": comp.component_id,
                "component_type": comp.component_type,
                "operating_state": comp.operating_state,
                "properties": dict(comp.properties),
                "supported_actions": list(comp.supported_actions),
            }
            for key, comp in observation.components.items()
        },
        "resources": dict(observation.resources),
    }
    parts: list[str] = [
        f"Current Observation (tick {observation.tick}):",
        json.dumps(visible_payload, sort_keys=True),
    ]
    if last_action_outcome:
        parts.append(f"Previous Action Outcome: {last_action_outcome}")
    if evaluation_targets:
        targets_data = [target.model_dump() for target in evaluation_targets]
        parts.append(
            "Required Prediction Targets: " + json.dumps(targets_data, sort_keys=True)
        )
    if retry_feedback:
        parts.append(f"Previous Response Rejected: {retry_feedback}")
    parts.append("Respond with valid JSON matching the participant schema.")
    return "\n\n".join(parts)
