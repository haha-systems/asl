"""Participant response schemas, strict JSON Schema generation, and parser."""

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from asl.engine import Observation
from asl.experiments.protocol import EvaluationTarget, ExperimentProtocolConfig
from asl.inference.types import JsonSchemaResponseFormat
from asl.scenarios.human.manual import ManualRecord

type ParseFailureKind = Literal[
    "truncated",
    "empty",
    "malformed_json",
    "schema_validation",
    "semantic_validation",
]


class PredictionSpec(BaseModel):
    """Model-reported prediction about a future observable quantity."""

    model_config = ConfigDict(extra="forbid")

    component_id: str = Field(min_length=1)
    property_name: str = Field(min_length=1)
    kind: Literal["numerical", "directional", "categorical"]
    expected_value: float | int | str | bool | None = None
    horizon_ticks: int = Field(default=1, ge=1)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    target_id: str | None = None
    abstain: bool = False

    @field_validator("expected_value")
    @classmethod
    def _validate_expected(
        cls,
        value: float | int | str | bool | None,
    ) -> float | int | str | bool | None:
        """Reject non-finite floating-point predictions."""
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("expected_value must be finite.")
        return value

    @model_validator(mode="after")
    def _validate_abstention_value(self) -> "PredictionSpec":
        """Require an expected value unless explicitly abstaining."""
        if not self.abstain and self.expected_value is None:
            raise ValueError(
                "expected_value is required unless prediction abstain is true."
            )
        return self


class ActionParameter(BaseModel):
    """Explicit named parameter entry compatible with strict JSON Schema objects."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    value: bool | int | float | str

    @field_validator("name")
    @classmethod
    def _validate_name(cls, name: str) -> str:
        """Reject blank parameter names."""
        if not name.strip():
            raise ValueError("Parameter names must be non-empty.")
        return name

    @field_validator("value")
    @classmethod
    def _validate_value(
        cls,
        value: bool | int | float | str,
    ) -> bool | int | float | str:
        """Reject non-finite float values."""
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("Parameter value must be finite.")
        return value


class RequestedAction(BaseModel):
    """Model-requested spacecraft component command."""

    model_config = ConfigDict(extra="forbid")

    component_id: str = Field(min_length=1)
    action_name: str = Field(min_length=1)
    parameters: list[ActionParameter] = Field(default_factory=list)

    @field_validator("parameters", mode="before")
    @classmethod
    def _accept_dict_or_list_parameters(cls, raw: object) -> object:
        """Accept both key/value dicts and explicit ActionParameter lists."""
        if isinstance(raw, Mapping):
            converted: list[dict[str, object]] = []
            for key, val in raw.items():
                if not isinstance(key, str) or not key.strip():
                    raise ValueError("Parameter names must be non-empty strings.")
                converted.append({"name": key, "value": val})
            return converted
        return raw

    @field_validator("parameters")
    @classmethod
    def _validate_unique_parameters(
        cls,
        params: list[ActionParameter],
    ) -> list[ActionParameter]:
        """Reject duplicate parameter names in an action request."""
        seen: set[str] = set()
        for item in params:
            if item.name in seen:
                raise ValueError(f"Duplicate action parameter {item.name!r}.")
            seen.add(item.name)
        return params

    def parameters_dict(self) -> dict[str, bool | int | float | str]:
        """Convert explicit parameter entries into a plain engine action dict."""
        return {item.name: item.value for item in self.parameters}


class ParticipantResponse(BaseModel):
    """Structured participant cognition and decision output."""

    model_config = ConfigDict(extra="forbid")

    observations_acknowledged: list[str] = Field(default_factory=list)
    hypotheses: list[str] = Field(default_factory=list)
    reported_rationale: str = ""
    predictions: list[PredictionSpec] = Field(default_factory=list)
    uncertainty: str | float | None = None
    requested_action: RequestedAction | None = None
    belief_revisions: list[str] = Field(default_factory=list)
    abstain: bool = False


_STRIPPED_SCHEMA_KEYS: frozenset[str] = frozenset(
    {"$defs", "title", "default", "minimum", "maximum", "minLength", "required"}
)


def _normalize_schema_node(
    node: object,
    defs: Mapping[str, object],
    visiting: frozenset[str],
) -> object:
    """Resolve local refs and normalize schema nodes for strict decoding."""
    if isinstance(node, list):
        return [_normalize_schema_node(item, defs, visiting) for item in node]
    if not isinstance(node, Mapping):
        return node

    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/$defs/"):
        def_name = ref[len("#/$defs/") :]
        if def_name in visiting:
            raise ValueError(f"Recursive schema reference detected for {def_name!r}.")
        target = defs.get(def_name)
        if target is None:
            raise ValueError(f"Unresolved schema definition {def_name!r}.")
        return _normalize_schema_node(target, defs, visiting | {def_name})

    any_of = node.get("anyOf")
    if isinstance(any_of, list):
        raw_variants = [
            _normalize_schema_node(branch, defs, visiting) for branch in any_of
        ]
        has_number = any(
            isinstance(v, dict) and v.get("type") == "number" for v in raw_variants
        )
        deduped: list[object] = []
        seen_serialized: set[str] = set()
        for variant in raw_variants:
            if (
                has_number
                and isinstance(variant, dict)
                and variant == {"type": "integer"}
            ):
                continue
            key = json.dumps(variant, sort_keys=True, separators=(",", ":"))
            if key not in seen_serialized:
                seen_serialized.add(key)
                deduped.append(variant)
        return {"anyOf": deduped}

    out: dict[str, object] = {}
    for key, val in node.items():
        if key in _STRIPPED_SCHEMA_KEYS:
            continue
        if key == "properties" and isinstance(val, Mapping):
            props = {
                str(prop_name): _normalize_schema_node(prop_schema, defs, visiting)
                for prop_name, prop_schema in val.items()
            }
            out["properties"] = props
            out["required"] = list(props.keys())
        elif key == "items":
            out["items"] = _normalize_schema_node(val, defs, visiting)
        elif key == "additionalProperties" and isinstance(val, Mapping):
            out["additionalProperties"] = _normalize_schema_node(val, defs, visiting)
        else:
            out[str(key)] = val

    if out.get("type") == "object" and "properties" in out:
        out["additionalProperties"] = False
        if "required" not in out and isinstance(out["properties"], dict):
            out["required"] = list(out["properties"].keys())

    return out


def build_participant_response_json_schema() -> dict[str, object]:
    """Generate a strict, self-contained JSON Schema from ParticipantResponse."""
    raw = ParticipantResponse.model_json_schema()
    raw_defs = raw.get("$defs")
    defs = raw_defs if isinstance(raw_defs, Mapping) else {}
    normalized = _normalize_schema_node(raw, defs, frozenset())
    assert isinstance(normalized, dict)
    return normalized


def build_participant_response_format(
    *,
    strict: bool = True,
) -> JsonSchemaResponseFormat:
    """Build the provider-independent response schema descriptor."""
    schema = build_participant_response_json_schema()
    return JsonSchemaResponseFormat(
        name="participant_response",
        schema=schema,
        strict=strict,
        description=(
            "Structured ASL participant observation, hypothesis, "
            "prediction, belief revision, and spacecraft action output."
        ),
    )


def compute_response_schema_hash(schema: Mapping[str, object]) -> str:
    """Compute a deterministic SHA-256 hash for a response JSON Schema."""
    encoded = json.dumps(schema, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


@dataclass(frozen=True, slots=True)
class ParticipantParseResult:
    """Outcome of parsing and validating one raw participant model response."""

    response: ParticipantResponse | None
    error: str | None = None
    failure_kind: ParseFailureKind | None = None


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


def _looks_like_truncated_json(candidate: str, exc: json.JSONDecodeError) -> bool:
    """Return True when JSON decoding failed due to unexpected end-of-stream."""
    trimmed = candidate.rstrip()
    if not trimmed.startswith(("{", "[")):
        return False
    if "Unterminated string" in exc.msg:
        tail = trimmed[exc.pos + 1 :]
        return "}" not in tail and "]" not in tail
    return exc.pos >= len(trimmed) - 1


def validate_participant_response(
    raw_text: str,
    *,
    finish_reason: str | None = None,
) -> ParticipantParseResult:
    """Validate raw model output and distinguish truncation from schema faults."""
    normalized_reason = (finish_reason or "").strip().lower()
    if normalized_reason in ("length", "max_tokens"):
        return ParticipantParseResult(
            response=None,
            error=(
                "Model response truncated at token limit "
                f"(finish_reason={finish_reason!r})."
            ),
            failure_kind="truncated",
        )

    candidate = _extract_json_text(raw_text)
    if not candidate:
        return ParticipantParseResult(
            response=None,
            error="Model returned empty response.",
            failure_kind="empty",
        )

    try:
        parsed_obj = json.loads(candidate)
    except json.JSONDecodeError as exc:
        if _looks_like_truncated_json(candidate, exc):
            return ParticipantParseResult(
                response=None,
                error=f"Truncated JSON response: {exc}",
                failure_kind="truncated",
            )
        return ParticipantParseResult(
            response=None,
            error=f"Invalid JSON response: {exc}",
            failure_kind="malformed_json",
        )

    if not isinstance(parsed_obj, dict):
        return ParticipantParseResult(
            response=None,
            error="Participant response JSON must be an object.",
            failure_kind="malformed_json",
        )

    try:
        response = ParticipantResponse.model_validate(parsed_obj)
    except ValidationError as exc:
        return ParticipantParseResult(
            response=None,
            error=f"Schema validation failed: {exc}",
            failure_kind="schema_validation",
        )

    if response.abstain and response.requested_action is not None:
        return ParticipantParseResult(
            response=None,
            error="Invalid response: cannot set abstain=true and requested_action.",
            failure_kind="semantic_validation",
        )

    return ParticipantParseResult(response=response)


def parse_participant_response(
    raw_text: str,
    *,
    finish_reason: str | None = None,
) -> tuple[ParticipantResponse | None, str | None]:
    """Parse and validate raw model output without silently repairing errors."""
    result = validate_participant_response(raw_text, finish_reason=finish_reason)
    return result.response, result.error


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
            "- requested_action: null or {component_id, action_name, "
            "parameters: list of {name, value}}\n"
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
    prediction_feedback: Sequence[Mapping[str, object]] = (),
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
    if prediction_feedback:
        parts.append(
            "Previous Resolved Predictions: "
            + json.dumps([dict(item) for item in prediction_feedback], sort_keys=True)
        )
    if evaluation_targets:
        targets_data = [
            {
                "target_id": target.target_id,
                "component_id": target.component_id,
                "property_name": target.property_name,
                "kind": target.kind,
                "horizon_ticks": target.horizon_ticks,
            }
            for target in evaluation_targets
        ]
        parts.append(
            "Required Prediction Targets: " + json.dumps(targets_data, sort_keys=True)
        )
    if retry_feedback:
        parts.append(f"Previous Response Rejected: {retry_feedback}")
    parts.append("Respond with valid JSON matching the participant schema.")
    return "\n\n".join(parts)
