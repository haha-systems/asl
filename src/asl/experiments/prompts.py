"""Versioned prompt loading, schema checking, and safe template rendering."""

import hashlib
import json
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from asl.engine import Observation
from asl.experiments.protocol import EvaluationTarget, ExperimentProtocolConfig
from asl.scenarios.human.manual import ManualRecord

PARTICIPANT_RESPONSE_SCHEMA_VERSION: str = "1.0.0"
JOURNAL_RESPONSE_SCHEMA_VERSION: str = "2.0.0"
SUPPORTED_RESPONSE_SCHEMA_VERSIONS: frozenset[str] = frozenset(
    {PARTICIPANT_RESPONSE_SCHEMA_VERSION, JOURNAL_RESPONSE_SCHEMA_VERSION}
)

ALLOWED_TEMPLATE_VARIABLES: frozenset[str] = frozenset(
    {
        "operating_manual",
        "protocol_settings",
        "initial_crew_status_report",
        "observation",
        "observation_id",
        "tick",
        "tick_duration_s",
        "required_prediction_targets",
        "previous_action_outcome",
        "prediction_feedback",
        "retry_feedback",
    }
)

_PROMPT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_TAG_RE = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)
_VAR_TAG_RE = re.compile(r"^\s*([a-z][a-z0-9_]*)\s*$")
_IF_OPEN_RE = re.compile(r"^\s*#if\s+([a-z][a-z0-9_]*)\s*$")
_IF_CLOSE_RE = re.compile(r"^\s*/if\s*$")
_IF_BLOCK_RE = re.compile(
    r"\{\{\s*#if\s+([a-z][a-z0-9_]*)\s*\}\}(.*?)\{\{\s*/if\s*\}\}",
    re.DOTALL,
)
_VAR_SUB_RE = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}")


class PromptTemplateError(ValueError):
    """Error raised when a prompt manifest or template is invalid or incomplete."""


def _sha256_text(text: str) -> str:
    """Compute a prefixed SHA-256 hex digest for UTF-8 text."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def default_prompts_dir() -> Path:
    """Return the default repository path containing versioned participant prompts."""
    repo_candidate = Path(__file__).resolve().parents[3] / "prompts" / "participant"
    if repo_candidate.is_dir():
        return repo_candidate
    return Path.cwd() / "prompts" / "participant"


@dataclass(frozen=True, slots=True)
class PromptBundle:
    """Immutable loaded versioned participant prompt bundle and provenance hashes."""

    prompt_id: str
    version: str
    description: str
    required_variables: tuple[str, ...]
    supported_response_schema_version: str
    manifest_text: str
    system_template: str
    tick_template: str
    manifest_hash: str
    system_template_hash: str
    tick_template_hash: str
    bundle_hash: str

    @property
    def journal_enabled(self) -> bool:
        """Return True when this prompt uses a journal-capable response schema."""
        return self.supported_response_schema_version == JOURNAL_RESPONSE_SCHEMA_VERSION

    def hashes_dict(self) -> dict[str, str]:
        """Return content SHA-256 hashes for manifest, templates, and full bundle."""
        return {
            "manifest": self.manifest_hash,
            "system": self.system_template_hash,
            "tick": self.tick_template_hash,
            "bundle": self.bundle_hash,
        }

    def templates_dict(self) -> dict[str, str]:
        """Return verbatim template contents for archival in ExperimentManifest."""
        return {
            "manifest": self.manifest_text,
            "system": self.system_template,
            "tick": self.tick_template,
        }

    def to_api_dict(self) -> dict[str, object]:
        """Return a JSON-serializable prompt bundle summary and preview payload."""
        return {
            "prompt_id": self.prompt_id,
            "version": self.version,
            "description": self.description,
            "required_variables": list(self.required_variables),
            "supported_response_schema_version": self.supported_response_schema_version,
            "journal_enabled": self.journal_enabled,
            "hashes": self.hashes_dict(),
            "system_template": self.system_template,
            "tick_template": self.tick_template,
        }


@dataclass(frozen=True, slots=True)
class PromptRenderContext:
    """Explicit string variables supplied to participant prompt templates."""

    protocol_settings: str = ""
    operating_manual: str = ""
    initial_crew_status_report: str = ""
    observation: str = ""
    observation_id: str = ""
    tick: str = ""
    tick_duration_s: str = ""
    required_prediction_targets: str = ""
    previous_action_outcome: str = ""
    prediction_feedback: str = ""
    retry_feedback: str = ""

    def as_mapping(self) -> dict[str, str]:
        """Return all explicit template variables as a flat string dictionary."""
        return {
            "operating_manual": self.operating_manual,
            "protocol_settings": self.protocol_settings,
            "initial_crew_status_report": self.initial_crew_status_report,
            "observation": self.observation,
            "observation_id": self.observation_id,
            "tick": self.tick,
            "tick_duration_s": self.tick_duration_s,
            "required_prediction_targets": self.required_prediction_targets,
            "previous_action_outcome": self.previous_action_outcome,
            "prediction_feedback": self.prediction_feedback,
            "retry_feedback": self.retry_feedback,
        }


def validate_template_syntax(
    template_text: str,
    *,
    template_name: str = "template",
) -> frozenset[str]:
    """Validate that template uses only whitelisted placeholders and #if blocks."""
    normalized = template_text.replace("\r\n", "\n")
    referenced: set[str] = set()
    if_stack: list[str] = []

    stripped_valid = _TAG_RE.sub("", normalized)
    if "{{" in stripped_valid:
        raise PromptTemplateError(
            f"{template_name} contains unclosed '{{{{' delimiter."
        )
    brace_depth = 0
    for ch in stripped_valid:
        if ch == "{":
            brace_depth += 1
        elif ch == "}":
            brace_depth -= 1
            if brace_depth < 0:
                raise PromptTemplateError(
                    f"{template_name} contains unmatched '}}}}' closing brace."
                )

    for match in _TAG_RE.finditer(normalized):
        inner = match.group(1)
        if_open = _IF_OPEN_RE.match(inner)
        if if_open is not None:
            if if_stack:
                raise PromptTemplateError(
                    f"{template_name} contains nested conditional block "
                    f"'#if {if_open.group(1)}', which is not permitted."
                )
            var_name = if_open.group(1)
            if var_name not in ALLOWED_TEMPLATE_VARIABLES:
                raise PromptTemplateError(
                    f"{template_name} references unsupported variable {var_name!r}."
                )
            if_stack.append(var_name)
            referenced.add(var_name)
            continue

        if _IF_CLOSE_RE.match(inner) is not None:
            if not if_stack:
                raise PromptTemplateError(
                    f"{template_name} contains unexpected '{{{{/if}}}}' without '#if'."
                )
            if_stack.pop()
            continue

        var_match = _VAR_TAG_RE.match(inner)
        if var_match is None:
            raise PromptTemplateError(
                f"{template_name} contains unsupported or unsafe expression "
                f"{{{{{inner.strip()}}}}}."
            )
        var_name = var_match.group(1)
        if var_name not in ALLOWED_TEMPLATE_VARIABLES:
            raise PromptTemplateError(
                f"{template_name} references unsupported variable {var_name!r}."
            )
        referenced.add(var_name)

    if if_stack:
        raise PromptTemplateError(
            f"{template_name} has unclosed '#if {if_stack[-1]}' conditional block."
        )
    return frozenset(referenced)


def validate_prompt_bundle_variables(
    bundle: PromptBundle,
    available_variables: Mapping[str, str],
) -> None:
    """Verify every required variable for a prompt bundle is non-empty."""
    missing = [
        name
        for name in bundle.required_variables
        if not available_variables.get(name, "").strip()
    ]
    if missing:
        joined = ", ".join(missing)
        raise PromptTemplateError(
            f"Prompt {bundle.prompt_id!r} v{bundle.version} missing required "
            f"template variable(s): {joined}."
        )


def render_template(
    template_text: str,
    variables: Mapping[str, str],
    *,
    required_variables: Sequence[str] = (),
    template_name: str = "template",
) -> str:
    """Safely render a template in single pass without code execution."""
    validate_template_syntax(template_text, template_name=template_name)
    for var_name in required_variables:
        if var_name not in ALLOWED_TEMPLATE_VARIABLES:
            raise PromptTemplateError(
                f"Required variable {var_name!r} is not an allowed template variable."
            )
        if not variables.get(var_name, "").strip():
            raise PromptTemplateError(
                f"{template_name} missing required template variable {var_name!r}."
            )

    text = template_text.replace("\r\n", "\n")

    def _replace_conditional(match: re.Match[str]) -> str:
        var_name = match.group(1)
        body = match.group(2)
        if not variables.get(var_name, "").strip():
            return ""
        if body.startswith("\n"):
            body = body[1:]
        if body.endswith("\n"):
            body = body[:-1]
        return body

    text = _IF_BLOCK_RE.sub(_replace_conditional, text)
    # Single-pass substitution prevents interpolated values from re-evaluating tags.
    text = _VAR_SUB_RE.sub(lambda m: variables.get(m.group(1), ""), text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def load_prompt_bundle(
    prompt_id: str,
    *,
    prompts_dir: Path | None = None,
    expected_schema_version: str | None = None,
) -> PromptBundle:
    """Load, validate, and hash a versioned participant prompt directory."""
    if not _PROMPT_ID_RE.match(prompt_id):
        raise PromptTemplateError(
            f"Invalid prompt_id {prompt_id!r}. "
            "Use alphanumeric, hyphen, or underscore characters only."
        )
    base_dir = prompts_dir if prompts_dir is not None else default_prompts_dir()
    prompt_dir = base_dir / prompt_id
    manifest_path = prompt_dir / "manifest.toml"
    system_path = prompt_dir / "system.md"
    tick_path = prompt_dir / "tick.md"

    if not prompt_dir.is_dir():
        raise PromptTemplateError(
            f"Prompt directory not found for prompt_id={prompt_id!r}: {prompt_dir}"
        )
    for path in (manifest_path, system_path, tick_path):
        if not path.is_file():
            raise PromptTemplateError(
                f"Prompt {prompt_id!r} missing required file {path.name}."
            )

    manifest_text = manifest_path.read_text(encoding="utf-8")
    try:
        raw_manifest = tomllib.loads(manifest_text)
    except tomllib.TOMLDecodeError as exc:
        raise PromptTemplateError(f"Invalid TOML in {manifest_path}: {exc}") from exc

    m_prompt_id = raw_manifest.get("prompt_id")
    m_version = raw_manifest.get("version")
    m_description = raw_manifest.get("description")
    m_schema_ver = raw_manifest.get("supported_response_schema_version")
    m_required = raw_manifest.get("required_variables")

    if not isinstance(m_prompt_id, str) or m_prompt_id != prompt_id:
        raise PromptTemplateError(
            f"Prompt manifest prompt_id {m_prompt_id!r} does not match {prompt_id!r}."
        )
    if not isinstance(m_version, str) or not m_version.strip():
        raise PromptTemplateError(f"Prompt {prompt_id!r} manifest missing 'version'.")
    if not isinstance(m_description, str) or not m_description.strip():
        raise PromptTemplateError(
            f"Prompt {prompt_id!r} manifest missing 'description'."
        )
    if not isinstance(m_schema_ver, str) or not m_schema_ver.strip():
        raise PromptTemplateError(
            f"Prompt {prompt_id!r} manifest missing "
            "'supported_response_schema_version'."
        )
    if expected_schema_version is not None:
        if m_schema_ver != expected_schema_version:
            raise PromptTemplateError(
                f"Prompt {prompt_id!r} expects response schema {m_schema_ver!r}, "
                f"but runtime schema version is {expected_schema_version!r}."
            )
    elif m_schema_ver not in SUPPORTED_RESPONSE_SCHEMA_VERSIONS:
        supported = ", ".join(sorted(SUPPORTED_RESPONSE_SCHEMA_VERSIONS))
        raise PromptTemplateError(
            f"Prompt {prompt_id!r} expects unsupported response schema "
            f"{m_schema_ver!r}. Supported versions: {supported}."
        )
    if not isinstance(m_required, list) or not all(
        isinstance(item, str) for item in m_required
    ):
        raise PromptTemplateError(
            f"Prompt {prompt_id!r} manifest 'required_variables' must be a string list."
        )
    unknown_required = [
        item for item in m_required if item not in ALLOWED_TEMPLATE_VARIABLES
    ]
    if unknown_required:
        raise PromptTemplateError(
            f"Prompt {prompt_id!r} requires unsupported variable(s): "
            f"{', '.join(unknown_required)}."
        )

    system_template = system_path.read_text(encoding="utf-8")
    tick_template = tick_path.read_text(encoding="utf-8")
    validate_template_syntax(system_template, template_name=f"{prompt_id}/system.md")
    validate_template_syntax(tick_template, template_name=f"{prompt_id}/tick.md")

    manifest_hash = _sha256_text(manifest_text)
    system_hash = _sha256_text(system_template)
    tick_hash = _sha256_text(tick_template)
    bundle_payload = json.dumps(
        {
            "prompt_id": m_prompt_id,
            "version": m_version,
            "description": m_description,
            "required_variables": m_required,
            "supported_response_schema_version": m_schema_ver,
            "manifest_hash": manifest_hash,
            "system_template_hash": system_hash,
            "tick_template_hash": tick_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    bundle_hash = _sha256_text(bundle_payload)

    return PromptBundle(
        prompt_id=m_prompt_id,
        version=m_version,
        description=m_description,
        required_variables=tuple(m_required),
        supported_response_schema_version=m_schema_ver,
        manifest_text=manifest_text,
        system_template=system_template,
        tick_template=tick_template,
        manifest_hash=manifest_hash,
        system_template_hash=system_hash,
        tick_template_hash=tick_hash,
        bundle_hash=bundle_hash,
    )


def list_prompt_bundles(*, prompts_dir: Path | None = None) -> tuple[PromptBundle, ...]:
    """Discover and load all valid versioned prompt bundles sorted by prompt_id."""
    base_dir = prompts_dir if prompts_dir is not None else default_prompts_dir()
    if not base_dir.is_dir():
        return ()
    bundles: list[PromptBundle] = []
    for entry in sorted(base_dir.iterdir(), key=lambda p: p.name):
        if entry.is_dir() and (entry / "manifest.toml").is_file():
            bundles.append(load_prompt_bundle(entry.name, prompts_dir=base_dir))
    return tuple(bundles)


def format_protocol_settings(protocol: ExperimentProtocolConfig) -> str:
    """Render deterministic participant protocol settings string."""
    return (
        f"Protocol flags: hypothesis={protocol.enable_hypothesis}, "
        f"prediction={protocol.enable_prediction}, action={protocol.enable_action}."
    )


def format_operating_manual(
    protocol: ExperimentProtocolConfig,
    manual_records: Sequence[ManualRecord],
) -> str:
    """Format participant-permitted operating manual records when enabled."""
    if not protocol.context.include_operating_manual or not manual_records:
        return ""
    return "\n\n".join(
        f"[{rec.record_id}] {rec.title}: {rec.content}" for rec in manual_records
    )


def serialize_visible_observation(observation: Observation) -> str:
    """Serialize only participant-visible Observation fields into canonical JSON."""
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
    return json.dumps(visible_payload, sort_keys=True)


def serialize_evaluation_targets(targets: Sequence[EvaluationTarget]) -> str:
    """Serialize required evaluation prediction targets, or empty string if none."""
    if not targets:
        return ""
    targets_data = [
        {
            "target_id": target.target_id,
            "component_id": target.component_id,
            "property_name": target.property_name,
            "kind": target.kind,
            "horizon_ticks": target.horizon_ticks,
        }
        for target in targets
    ]
    return json.dumps(targets_data, sort_keys=True)


def serialize_prediction_feedback(
    prediction_feedback: Sequence[Mapping[str, object]],
) -> str:
    """Serialize resolved prediction feedback entries, or empty string if none."""
    if not prediction_feedback:
        return ""
    return json.dumps([dict(item) for item in prediction_feedback], sort_keys=True)


def render_system_prompt(
    bundle: PromptBundle,
    protocol: ExperimentProtocolConfig,
    manual_records: Sequence[ManualRecord] = (),
    *,
    initial_crew_status_report: str = "",
) -> str:
    """Render system instructions from frozen PromptBundle and permitted manual."""
    system_vars = validate_template_syntax(
        bundle.system_template,
        template_name=f"{bundle.prompt_id}/system.md",
    )
    required_for_system = [
        var for var in bundle.required_variables if var in system_vars
    ]
    context = PromptRenderContext(
        protocol_settings=format_protocol_settings(protocol),
        operating_manual=format_operating_manual(protocol, manual_records),
        initial_crew_status_report=initial_crew_status_report,
    )
    return render_template(
        bundle.system_template,
        context.as_mapping(),
        required_variables=required_for_system,
        template_name=f"{bundle.prompt_id}/system.md",
    )


def render_tick_prompt(
    bundle: PromptBundle,
    observation: Observation,
    *,
    tick_duration_s: float = 60.0,
    evaluation_targets: Sequence[EvaluationTarget] = (),
    last_action_outcome: str | None = None,
    prediction_feedback: Sequence[Mapping[str, object]] = (),
    retry_feedback: str | None = None,
    protocol: ExperimentProtocolConfig | None = None,
) -> str:
    """Render per-tick prompt from frozen PromptBundle and visible observation."""
    tick_vars = validate_template_syntax(
        bundle.tick_template,
        template_name=f"{bundle.prompt_id}/tick.md",
    )
    required_for_tick = [var for var in bundle.required_variables if var in tick_vars]
    duration_str = (
        str(int(tick_duration_s))
        if float(tick_duration_s).is_integer()
        else str(tick_duration_s)
    )
    context = PromptRenderContext(
        protocol_settings=(
            format_protocol_settings(protocol) if protocol is not None else ""
        ),
        observation=serialize_visible_observation(observation),
        observation_id=observation.observation_id,
        tick=str(observation.tick),
        tick_duration_s=duration_str,
        required_prediction_targets=serialize_evaluation_targets(evaluation_targets),
        previous_action_outcome=last_action_outcome or "",
        prediction_feedback=serialize_prediction_feedback(prediction_feedback),
        retry_feedback=retry_feedback or "",
    )
    return render_template(
        bundle.tick_template,
        context.as_mapping(),
        required_variables=required_for_tick,
        template_name=f"{bundle.prompt_id}/tick.md",
    )
