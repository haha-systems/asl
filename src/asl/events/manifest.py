"""Experiment manifest schema, secret sanitization, and provenance helpers."""

import hashlib
import json
import subprocess
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from asl.events.schema import utc_now_iso
from asl.scenarios.human.manual import get_odyssey_manual

_SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "authorization",
    "auth_header",
    "secret",
    "password",
    "bearer",
)


def sanitize_secrets(value: object) -> object:
    """Recursively remove sensitive credential keys before storage."""
    if isinstance(value, Mapping):
        cleaned: dict[str, object] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(token in lowered for token in _SENSITIVE_KEY_TOKENS):
                continue
            cleaned[str(key)] = sanitize_secrets(item)
        return cleaned
    if isinstance(value, list):
        return [sanitize_secrets(item) for item in value]
    if isinstance(value, tuple):
        return [sanitize_secrets(item) for item in value]
    return value


def sanitize_mapping(data: Mapping[str, object]) -> dict[str, object]:
    """Return a JSON-safe mapping with sensitive credential keys removed."""
    result = sanitize_secrets(data)
    assert isinstance(result, dict)
    return result


def get_git_commit() -> str | None:
    """Return current Git commit hash if available, or None."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=2.0,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    commit = proc.stdout.strip()
    return commit or None


def compute_manual_hash() -> str:
    """Compute a deterministic SHA-256 digest of the Odyssey operating manual."""
    records = [
        {
            "record_id": rec.record_id,
            "system": rec.system,
            "component_id": rec.component_id,
            "topic": rec.topic,
            "title": rec.title,
            "content": rec.content,
        }
        for rec in get_odyssey_manual()
    ]
    encoded = json.dumps(records, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


class ExperimentManifest(BaseModel):
    """Complete provenance and configuration record for an experiment run."""

    model_config = ConfigDict(frozen=False)

    run_id: str
    branch_id: str = "main"
    protocol_id: str
    protocol_version: str
    scenario_id: str
    scenario_version: str
    scenario_compatibility_id: str
    asl_git_commit: str | None = None
    simulation_seed: int
    inference_seed: int | None = None
    model_id: str | None = None
    model_revision: str | None = None
    backend_name: str
    backend_version: str
    backend_endpoint: str | None = None
    model_precision: str | None = None
    model_quantization: str | None = None
    sampling: dict[str, Any] = Field(default_factory=dict)
    output_mode: str = "prompt_json"
    response_schema_name: str | None = None
    response_schema_hash: str | None = None
    response_schema: dict[str, Any] | None = None
    reference_experiment_version: str | None = None
    prediction_feedback_policy: str = "disabled"
    enable_action: bool = True
    strict_context_integrity: bool = False
    context_window_tokens: int | None = None
    context_policy: dict[str, Any] = Field(default_factory=dict)
    participant_instructions: str = ""
    operating_manual_version: str | None = None
    operating_manual_hash: str | None = None
    scheduled_interventions: list[dict[str, Any]] = Field(default_factory=list)
    budgets: dict[str, Any] = Field(default_factory=dict)
    evaluation_config: dict[str, Any] = Field(default_factory=dict)
    started_at_utc: str = Field(default_factory=utc_now_iso)
    completed_at_utc: str | None = None
    completion_status: str = "created"
    parent_run_id: str | None = None
    parent_checkpoint_id: str | None = None
    reference_experiment_id: str | None = None
