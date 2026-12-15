"""Participant response schemas, strict JSON Schema generation, and parser."""

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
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
from asl.experiments.prompts import (
    JOURNAL_RESPONSE_SCHEMA_VERSION,
    PARTICIPANT_RESPONSE_SCHEMA_VERSION,
    PromptBundle,
    load_prompt_bundle,
    render_system_prompt,
    render_tick_prompt,
)
from asl.experiments.protocol import EvaluationTarget, ExperimentProtocolConfig
from asl.inference.types import JsonSchemaResponseFormat
from asl.scenarios.human.manual import ManualRecord

type ParseFailureKind = Literal[
    "truncated",
    "reasoning_budget_exhausted",
    "context_overflow",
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
    """Structured participant cognition and decision output (schema v1.0.0)."""

    model_config = ConfigDict(extra="forbid")

    observations_acknowledged: list[str] = Field(default_factory=list)
    hypotheses: list[str] = Field(default_factory=list)
    reported_rationale: str = ""
    predictions: list[PredictionSpec] = Field(default_factory=list)
    uncertainty: str | float | None = None
    requested_action: RequestedAction | None = None
    belief_revisions: list[str] = Field(default_factory=list)
    abstain: bool = False


class ParticipantResponseV2(ParticipantResponse):
    """Structured participant output supporting an optional journal entry (v2.0.0)."""

    model_config = ConfigDict(extra="forbid")

    journal_entry: str | None = None


class JournalEntryRecord(BaseModel):
    """Verbatim self-reported participant journal entry with provenance."""

    entry_id: str
    tick: int
    observation_id: str
    request_id: str
    timestamp_utc: str
    entry_text: str
    char_count: int
    measured_journal_tokens: int | None = None
    estimated_journal_tokens: int
    token_measurement_source: Literal[
        "backend_reported", "client_estimated", "unavailable"
    ] = "client_estimated"


def estimate_journal_tokens(text: str | None) -> int:
    """Estimate journal entry tokens (~4 chars/token) explicitly for diagnostics."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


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


def _response_model_for_version(schema_version: str) -> type[ParticipantResponse]:
    """Resolve the strict Pydantic model class for a schema version string."""
    if schema_version == PARTICIPANT_RESPONSE_SCHEMA_VERSION:
        return ParticipantResponse
    if schema_version == JOURNAL_RESPONSE_SCHEMA_VERSION:
        return ParticipantResponseV2
    raise ValueError(
        f"Unsupported participant response schema_version {schema_version!r}."
    )


def build_participant_response_json_schema(
    schema_version: str = PARTICIPANT_RESPONSE_SCHEMA_VERSION,
) -> dict[str, object]:
    """Generate a strict, self-contained JSON Schema for schema_version."""
    model_cls = _response_model_for_version(schema_version)
    raw = model_cls.model_json_schema()
    raw_defs = raw.get("$defs")
    defs = raw_defs if isinstance(raw_defs, Mapping) else {}
    normalized = _normalize_schema_node(raw, defs, frozenset())
    assert isinstance(normalized, dict)
    return normalized


def build_participant_response_format(
    *,
    strict: bool = True,
    schema_version: str = PARTICIPANT_RESPONSE_SCHEMA_VERSION,
) -> JsonSchemaResponseFormat:
    """Build the provider-independent response schema descriptor."""
    schema = build_participant_response_json_schema(schema_version=schema_version)
    name = (
        "participant_response"
        if schema_version == PARTICIPANT_RESPONSE_SCHEMA_VERSION
        else "participant_response_v2"
    )
    return JsonSchemaResponseFormat(
        name=name,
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
    reasoning_text: str | None = None,
    reasoning_tokens: int | None = None,
    reasoning_budget_tokens: int | None = None,
    prompt_truncated: bool = False,
    schema_version: str = PARTICIPANT_RESPONSE_SCHEMA_VERSION,
) -> ParticipantParseResult:
    """Validate raw model output and classify truncation or budget exhaustion."""
    normalized_reason = (finish_reason or "").strip().lower()
    if normalized_reason in ("context_length_exceeded", "prompt_too_long"):
        return ParticipantParseResult(
            response=None,
            error=(
                "Inference request exceeded context length "
                f"(finish_reason={finish_reason!r})."
            ),
            failure_kind="context_overflow",
        )
    if normalized_reason in ("length", "max_tokens"):
        has_reasoning = bool(reasoning_text and reasoning_text.strip()) or (
            reasoning_tokens is not None and reasoning_tokens > 0
        )
        if not raw_text.strip() and has_reasoning:
            return ParticipantParseResult(
                response=None,
                error=(
                    "Completion limit reached during reasoning before answer "
                    f"generation (finish_reason={finish_reason!r})."
                ),
                failure_kind="reasoning_budget_exhausted",
            )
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
        if (
            reasoning_tokens is not None
            and reasoning_budget_tokens is not None
            and reasoning_tokens >= reasoning_budget_tokens
        ):
            return ParticipantParseResult(
                response=None,
                error=(
                    "Reasoning budget exhausted before answer generation "
                    f"({reasoning_tokens} >= {reasoning_budget_tokens} tokens)."
                ),
                failure_kind="reasoning_budget_exhausted",
            )
        if prompt_truncated:
            return ParticipantParseResult(
                response=None,
                error="Prompt truncated before answer generation.",
                failure_kind="context_overflow",
            )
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
        model_cls = _response_model_for_version(schema_version)
        response = model_cls.model_validate(parsed_obj)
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
    *,
    prompt_bundle: PromptBundle | None = None,
    prompts_dir: Path | None = None,
) -> str:
    """Build system instructions using only participant-permitted manual records."""
    bundle = prompt_bundle or load_prompt_bundle(
        protocol.prompt_id,
        prompts_dir=prompts_dir,
    )
    return render_system_prompt(bundle, protocol, manual_records)


def format_observation_prompt(
    observation: Observation,
    *,
    evaluation_targets: Sequence[EvaluationTarget] = (),
    last_action_outcome: str | None = None,
    prediction_feedback: Sequence[Mapping[str, object]] = (),
    retry_feedback: str | None = None,
    prompt_bundle: PromptBundle | None = None,
    prompts_dir: Path | None = None,
    tick_duration_s: float = 60.0,
) -> str:
    """Serialize only permitted Observation fields into a participant user prompt."""
    bundle = prompt_bundle or load_prompt_bundle("p0", prompts_dir=prompts_dir)
    return render_tick_prompt(
        bundle,
        observation,
        tick_duration_s=tick_duration_s,
        evaluation_targets=evaluation_targets,
        last_action_outcome=last_action_outcome,
        prediction_feedback=prediction_feedback,
        retry_feedback=retry_feedback,
    )
