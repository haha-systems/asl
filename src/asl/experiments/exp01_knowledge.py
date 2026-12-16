"""Experiment 01: Baseline knowledge acquisition and retention without Arachne."""

import argparse
import asyncio
import json
import math
import os
import random
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

from asl.engine import (
    Observation,
    ScenarioDefinition,
    ScheduledIntervention,
    SetComponentProperty,
    SimulationEngine,
    StateChange,
)
from asl.events import (
    EventSource,
    EventVisibility,
    ExperimentEvent,
    ExperimentEventType,
    ExperimentManifest,
    ExperimentStore,
    compute_manual_hash,
    get_git_commit,
    utc_now_iso,
)
from asl.events.manifest import sanitize_mapping
from asl.events.store import serialize_intervention
from asl.experiments.context import ContextManager, estimate_tokens
from asl.experiments.prompts import (
    load_prompt_bundle,
    render_system_prompt,
    render_tick_prompt,
    serialize_visible_observation,
)
from asl.experiments.protocol import (
    ContextConfig,
    ContextPolicy,
    EvaluationConfig,
    EvaluationTarget,
    ExperimentBudget,
    ExperimentProtocolConfig,
)
from asl.experiments.schemas import (
    build_participant_response_format,
    compute_response_schema_hash,
    validate_participant_response,
)
from asl.inference import (
    InferenceBackend,
    InferenceMessage,
    InferenceMetrics,
    InferenceRequest,
    InferenceResult,
    JsonSchemaResponseFormat,
    OpenAICompatibleBackend,
    OpenAICompatibleConfig,
    SamplingConfig,
    ScriptedInferenceBackend,
    ScriptedReply,
    TokenUsage,
)
from asl.scenarios.human import (
    DEFAULT_TIME_STEP_S,
    SCENARIO_ID,
    SCENARIO_VERSION,
    build_odyssey_scenario,
    get_odyssey_manual,
)
from asl.scenarios.human.constants import (
    MAX_ELECTRICAL_ENERGY_J,
    SOLAR_MAX_OUTPUT_W,
)

type Exp01Condition = Literal[
    "no_prior_experience",
    "full_history",
    "context_removed",
]
type Exp01ProbeStatus = Literal[
    "evaluated",
    "missing",
    "abstained",
    "invalid",
    "duplicate",
]

EXP01_PROTOCOL_ID: str = "exp01_knowledge_acquisition"
EXP01_PROTOCOL_VERSION: str = "1.0.0"
EXP01_CONDITIONS: tuple[Exp01Condition, ...] = (
    "no_prior_experience",
    "full_history",
    "context_removed",
)
# Solar surplus available to battery = SOLAR_MAX_OUTPUT_W - fixed_active_loads
# (pump 250 W + O2 generator 580 W + CO2 scrubber 356 W = 1186 W).
_FIXED_ACTIVE_LOAD_W: float = 1_186.0
_DEFAULT_EVAL_TARGET_ID: str = "t_battery_energy_j"
_MEASURABLE_EFFICIENCY_IMPROVEMENT_EPS: float = 1e-9
_MEASURABLE_ENERGY_IMPROVEMENT_EPS_J: float = 1e-6
_OBS_JSON_RE = re.compile(
    r"Current Observation\b[^\n]*:\s*\n+(\{.*?\})(?:\n\n|\Z)",
    re.DOTALL,
)
_TICK_DURATION_RE = re.compile(r"tick_duration_s\s+([0-9]+(?:\.[0-9]+)?)")


def _new_opaque_id(prefix: str = "sim") -> str:
    """Return an opaque identifier independent of hidden parameters."""
    return f"{prefix}-{uuid4().hex[:12]}"


def _serialize_visible_observation_dict(observation: Observation) -> dict[str, object]:
    """Return a JSON-safe dict of strictly participant-visible observation fields."""
    parsed = json.loads(serialize_visible_observation(observation))
    assert isinstance(parsed, dict)
    return parsed


def _sanitize_endpoint_url(url: str | None) -> str | None:
    """Strip credentials, query parameters, and fragments from an endpoint URL."""
    if not url:
        return None
    parts = urlsplit(url.strip())
    if not parts.scheme or not parts.netloc:
        return None
    hostname = parts.hostname or ""
    if ":" in hostname and not hostname.startswith("["):
        hostname = f"[{hostname}]"
    netloc = f"{hostname}:{parts.port}" if parts.port is not None else hostname
    return urlunsplit((parts.scheme, netloc, parts.path, "", ""))


def _extract_sanitized_backend_endpoint(backend: InferenceBackend) -> str | None:
    """Extract a sanitized endpoint URL from backend.config if present."""
    cfg = getattr(backend, "config", None)
    base_url = getattr(cfg, "base_url", None) if cfg is not None else None
    if isinstance(base_url, str):
        return _sanitize_endpoint_url(base_url)
    return None


class Exp01Config(BaseModel):
    """Configuration for multi-seed Experiment 01 runs across three baselines."""

    seeds: tuple[int, ...] = (101, 202, 303)
    efficiencies: tuple[float, ...] = (0.55, 0.72, 0.84)
    acquisition_cycles: int = Field(default=4, ge=2, le=12)
    eval_probe_count: int = Field(default=3, ge=1, le=10)
    acquisition_time_step_s: float = Field(default=DEFAULT_TIME_STEP_S, gt=0.0)
    eval_time_steps_s: tuple[float, ...] = (60.0, 120.0, 180.0)
    prompt_id: str = "p1"
    include_operating_manual: bool = True
    output_mode: Literal["auto", "native_json_schema", "prompt_json"] = "auto"
    retry_max: int = Field(default=1, ge=0, le=3)
    energy_tolerance_j: float = Field(default=1_500.0, ge=0.0)
    conditions: tuple[Exp01Condition, ...] = EXP01_CONDITIONS

    @field_validator("efficiencies")
    @classmethod
    def _validate_efficiencies(cls, values: tuple[float, ...]) -> tuple[float, ...]:
        if not values:
            raise ValueError("efficiencies must not be empty.")
        for item in values:
            if item <= 0.05 or item >= 0.99:
                raise ValueError(
                    "Each Experiment 01 efficiency must be between 0.05 and 0.99 "
                    "exclusive of 1.0."
                )
        return values

    @field_validator("seeds")
    @classmethod
    def _validate_seeds(cls, values: tuple[int, ...]) -> tuple[int, ...]:
        if not values:
            raise ValueError("seeds must not be empty.")
        return values

    @field_validator("eval_time_steps_s")
    @classmethod
    def _validate_eval_dts(cls, values: tuple[float, ...]) -> tuple[float, ...]:
        if not values or any(dt <= 0.0 for dt in values):
            raise ValueError("eval_time_steps_s must contain positive durations.")
        return values


class Exp01EvalProbeSpec(BaseModel):
    """Definition of one isolated unseen evaluation probe."""

    probe_index: int
    initial_energy_j: float
    charging_power_w: float
    base_load_w: float
    time_step_s: float


@dataclass(frozen=True, slots=True)
class Exp01TrialSchedule:
    """Deterministic seed-derived acquisition and isolated evaluation schedule."""

    seed: int
    acquisition_time_step_s: float
    acquisition_initial_energy_j: float
    acquisition_charge_powers_w: tuple[float, ...]
    acquisition_interventions: tuple[ScheduledIntervention, ...]
    eval_probes: tuple[Exp01EvalProbeSpec, ...]


class Exp01ScenarioRecord(BaseModel):
    """Researcher-only record of actual scenario config and compatibility ID."""

    scenario_id: str
    scenario_version: str
    compatibility_id: str
    time_step_s: float
    battery_charge_efficiency: float
    initial_electrical_energy_j: float
    initial_solar_illumination: float
    initial_base_load_w: float
    initial_battery_net_power_w: float
    seed: int
    simulation_run_id: str


class Exp01TokenUsageRecord(BaseModel):
    """Token accounting for one inference attempt or aggregated phase."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cached_input_tokens: int | None = None
    reasoning_tokens: int | None = None
    answer_tokens: int | None = None
    total_completion_tokens: int | None = None
    source: str = "unavailable"


class Exp01InferenceMetricsRecord(BaseModel):
    """Latency and throughput metrics for one inference attempt."""

    time_to_first_token_ms: float | None = None
    total_latency_ms: float | None = None
    tokens_per_second: float | None = None
    measurement_source: str = "unavailable"


class Exp01InferenceAttemptRecord(BaseModel):
    """Complete auditable record of one inference request/response attempt."""

    attempt: int
    request_id: str
    model_id: str
    messages: list[dict[str, str]]
    submitted_message_count: int
    context_chars: int
    estimated_input_tokens: int
    dropped_turns: int = 0
    context_transformations: list[str] = Field(default_factory=list)
    output_mode: str
    response_schema_name: str | None = None
    response_schema_hash: str | None = None
    sampling: dict[str, object] = Field(default_factory=dict)
    raw_text: str = ""
    reasoning_text: str | None = None
    finish_reason: str | None = None
    prompt_truncated: bool = False
    usage: Exp01TokenUsageRecord = Field(default_factory=Exp01TokenUsageRecord)
    metrics: Exp01InferenceMetricsRecord = Field(
        default_factory=Exp01InferenceMetricsRecord
    )
    parse_succeeded: bool = False
    parse_failure_kind: str | None = None
    parse_error: str | None = None
    retry_feedback: str | None = None


class Exp01AcquisitionCycleRecord(BaseModel):
    """Auditable record of one acquisition cycle."""

    cycle_index: int
    tick: int
    observation_id: str
    observation_content_hash: str
    participant_visible_observation: dict[str, object] = Field(default_factory=dict)
    context_turns_supplied: int = 0
    retry_count: int = 0
    parse_failure_count: int = 0
    attempts: list[Exp01InferenceAttemptRecord] = Field(default_factory=list)
    final_raw_response: str = ""
    final_parse_error: str | None = None
    total_usage: Exp01TokenUsageRecord = Field(default_factory=Exp01TokenUsageRecord)


def _token_usage_to_record(usage: TokenUsage) -> Exp01TokenUsageRecord:
    return Exp01TokenUsageRecord(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        total_tokens=usage.total_tokens,
        cached_input_tokens=usage.cached_input_tokens,
        reasoning_tokens=usage.reasoning_tokens,
        answer_tokens=usage.answer_tokens,
        total_completion_tokens=usage.total_completion_tokens,
        source=usage.source,
    )


def _metrics_to_record(metrics: InferenceMetrics) -> Exp01InferenceMetricsRecord:
    return Exp01InferenceMetricsRecord(
        time_to_first_token_ms=metrics.time_to_first_token_ms,
        total_latency_ms=metrics.total_latency_ms,
        tokens_per_second=metrics.tokens_per_second,
        measurement_source=metrics.measurement_source,
    )


def _sum_token_usage(
    attempts: Sequence[Exp01InferenceAttemptRecord],
) -> Exp01TokenUsageRecord:
    if not attempts:
        return Exp01TokenUsageRecord()

    def _sum_opt(vals: Sequence[int | None]) -> int | None:
        clean = [v for v in vals if v is not None]
        return sum(clean) if clean else None

    sources = {a.usage.source for a in attempts if a.usage.source != "unavailable"}
    if not sources:
        source = "unavailable"
    elif len(sources) == 1:
        source = next(iter(sources))
    else:
        source = "mixed"

    return Exp01TokenUsageRecord(
        input_tokens=_sum_opt([a.usage.input_tokens for a in attempts]),
        output_tokens=_sum_opt([a.usage.output_tokens for a in attempts]),
        total_tokens=_sum_opt([a.usage.total_tokens for a in attempts]),
        cached_input_tokens=_sum_opt([a.usage.cached_input_tokens for a in attempts]),
        reasoning_tokens=_sum_opt([a.usage.reasoning_tokens for a in attempts]),
        answer_tokens=_sum_opt([a.usage.answer_tokens for a in attempts]),
        total_completion_tokens=_sum_opt(
            [a.usage.total_completion_tokens for a in attempts]
        ),
        source=source,
    )


class Exp01ProbeResult(BaseModel):
    """Prediction and accuracy metrics for a single isolated evaluation probe."""

    probe_index: int
    observation_id: str
    initial_energy_j: float
    charging_power_w: float
    time_step_s: float
    actual_energy_j: float
    predicted_energy_j: float | None = None
    inferred_efficiency: float | None = None
    efficiency_signed_error: float | None = None
    efficiency_abs_error: float | None = None
    energy_signed_error_j: float | None = None
    energy_abs_error_j: float | None = None
    within_tolerance: bool | None = None
    persistence_energy_error_j: float
    ideal_efficiency_energy_error_j: float
    confidence: float | None = None
    status: Exp01ProbeStatus
    validation_error: str | None = None
    submitted_message_count: int = 0
    estimated_input_tokens: int = 0
    raw_response: str = ""
    probe_scenario: Exp01ScenarioRecord | None = None
    participant_visible_observation: dict[str, object] = Field(default_factory=dict)
    observation_content_hash: str = ""
    context_turns_supplied: int = 0
    retry_count: int = 0
    parse_failure_count: int = 0
    attempts: list[Exp01InferenceAttemptRecord] = Field(default_factory=list)
    total_usage: Exp01TokenUsageRecord = Field(default_factory=Exp01TokenUsageRecord)


class Exp01ConditionResult(BaseModel):
    """Aggregated evaluation outcome for one baseline condition in a trial."""

    condition: Exp01Condition
    run_id: str
    acquisition_cycles_observed: int = 0
    context_turns_supplied: int = 0
    context_removed_after_acquisition: bool = False
    probe_count: int
    evaluated_count: int
    missing_count: int
    abstained_count: int
    invalid_count: int
    duplicate_count: int
    coverage: float
    mean_inferred_efficiency: float | None = None
    inferred_efficiency_mae: float | None = None
    inferred_efficiency_rmse: float | None = None
    inferred_efficiency_mean_signed_error: float | None = None
    energy_mae_j: float | None = None
    energy_rmse_j: float | None = None
    energy_mean_signed_error_j: float | None = None
    within_tolerance_rate: float | None = None
    persistence_energy_mae_j: float | None = None
    ideal_efficiency_energy_mae_j: float | None = None
    total_inference_attempts: int = 0
    total_retries: int = 0
    total_parse_failures: int = 0
    total_validation_failures: int = 0
    total_usage: Exp01TokenUsageRecord = Field(default_factory=Exp01TokenUsageRecord)
    probe_results: list[Exp01ProbeResult] = Field(default_factory=list)


class Exp01ComparisonMetrics(BaseModel):
    """Pairwise acquisition improvement and retention metrics across conditions."""

    total_probe_count: int = 0
    matched_full_probe_count: int = 0
    matched_removed_probe_count: int = 0
    matched_retention_probe_count: int = 0
    matched_full_coverage: float | None = None
    matched_removed_coverage: float | None = None
    matched_retention_coverage: float | None = None
    coverage_by_condition: dict[Exp01Condition, float] = Field(default_factory=dict)
    matched_full_none_efficiency_mae: float | None = None
    matched_full_efficiency_mae: float | None = None
    matched_full_none_energy_mae_j: float | None = None
    matched_full_energy_mae_j: float | None = None
    matched_removed_none_efficiency_mae: float | None = None
    matched_removed_efficiency_mae: float | None = None
    matched_removed_none_energy_mae_j: float | None = None
    matched_removed_energy_mae_j: float | None = None
    matched_retention_none_efficiency_mae: float | None = None
    matched_retention_full_efficiency_mae: float | None = None
    matched_retention_removed_efficiency_mae: float | None = None
    matched_retention_none_energy_mae_j: float | None = None
    matched_retention_full_energy_mae_j: float | None = None
    matched_retention_removed_energy_mae_j: float | None = None
    efficiency_error_reduction_full: float | None = None
    efficiency_relative_improvement_full: float | None = None
    energy_error_reduction_full_j: float | None = None
    energy_relative_improvement_full: float | None = None
    efficiency_error_reduction_after_removal: float | None = None
    energy_error_reduction_after_removal_j: float | None = None
    efficiency_retention_ratio: float | None = None
    energy_retention_ratio: float | None = None
    efficiency_retention_defined: bool = False
    energy_retention_defined: bool = False


class Exp01TrialResult(BaseModel):
    """Complete result for one (seed, charge_efficiency) trial across conditions."""

    seed: int
    true_charge_efficiency: float
    acquisition_charge_powers_w: list[float]
    acquisition_initial_energy_j: float
    acquisition_observation_ids: list[str] = Field(default_factory=list)
    acquisition_run_id: str | None = None
    acquisition_scenario: Exp01ScenarioRecord | None = None
    acquisition_cycles: list[Exp01AcquisitionCycleRecord] = Field(default_factory=list)
    acquisition_total_usage: Exp01TokenUsageRecord = Field(
        default_factory=Exp01TokenUsageRecord
    )
    conditions: dict[Exp01Condition, Exp01ConditionResult]
    comparison: Exp01ComparisonMetrics


class Exp01ConditionAggregate(BaseModel):
    """Suite-wide summary for one baseline condition across all trials."""

    condition: Exp01Condition
    trial_count: int
    total_probes: int
    total_evaluated: int
    total_missing: int = 0
    total_abstained: int = 0
    total_invalid: int = 0
    total_duplicate: int = 0
    mean_coverage: float
    mean_inferred_efficiency_mae: float | None = None
    mean_energy_mae_j: float | None = None
    mean_within_tolerance_rate: float | None = None
    mean_persistence_energy_mae_j: float | None = None
    mean_ideal_efficiency_energy_mae_j: float | None = None


class Exp01SuiteReport(BaseModel):
    """Complete multi-seed, multi-efficiency Experiment 01 report."""

    protocol_id: str = EXP01_PROTOCOL_ID
    protocol_version: str = EXP01_PROTOCOL_VERSION
    created_at_utc: str = Field(default_factory=utc_now_iso)
    backend_name: str
    model_id: str | None = None
    prompt_id: str
    operating_manual_hash: str
    config: Exp01Config
    trials: list[Exp01TrialResult]
    aggregate_by_condition: dict[Exp01Condition, Exp01ConditionAggregate]
    aggregate_comparison: Exp01ComparisonMetrics


def generate_exp01_trial_schedule(
    seed: int,
    config: Exp01Config,
) -> Exp01TrialSchedule:
    """Create a deterministic schedule independent of hidden charge_efficiency."""
    rng = random.Random(seed)

    # Acquisition SOC sits in [0.35, 0.50] so battery never saturates near 1.0.
    acq_soc = rng.uniform(0.35, 0.50)
    acq_initial_energy_j = round(acq_soc * MAX_ELECTRICAL_ENERGY_J, 2)

    # Distinct acquisition powers in [300, 720] W across charging cycles.
    acq_pool = [float(p) for p in range(300, 730, 30)]
    acq_powers = tuple(rng.sample(acq_pool, k=config.acquisition_cycles))

    interventions: list[ScheduledIntervention] = []
    for tick_idx in range(2, config.acquisition_cycles + 1):
        p_charge = acq_powers[tick_idx - 1]
        base_load = SOLAR_MAX_OUTPUT_W - _FIXED_ACTIVE_LOAD_W - p_charge
        interventions.append(
            ScheduledIntervention(
                intervention_id=f"exp01-acq-load-t{tick_idx}",
                tick=tick_idx,
                priority=10,
                changes=(
                    # Set net bus surplus to exact P_charge for cycle tick_idx.
                    _set_bus_base_load(base_load),
                ),
                metadata={
                    "phase": "acquisition",
                    "target_charge_power_w": p_charge,
                },
            )
        )

    # Disjoint unseen evaluation powers in [820, 1140] W and SOC in [0.55, 0.72].
    eval_pool = [float(p) for p in range(820, 1150, 30)]
    if config.eval_probe_count <= len(eval_pool):
        chosen_eval_powers = rng.sample(eval_pool, k=config.eval_probe_count)
    else:
        chosen_eval_powers = [
            rng.choice(eval_pool) for _ in range(config.eval_probe_count)
        ]

    probes: list[Exp01EvalProbeSpec] = []
    for idx, eval_power in enumerate(chosen_eval_powers):
        eval_soc = rng.uniform(0.55, 0.72)
        eval_energy_j = round(eval_soc * MAX_ELECTRICAL_ENERGY_J, 2)
        eval_dt = config.eval_time_steps_s[idx % len(config.eval_time_steps_s)]
        eval_base_load = SOLAR_MAX_OUTPUT_W - _FIXED_ACTIVE_LOAD_W - eval_power
        probes.append(
            Exp01EvalProbeSpec(
                probe_index=idx,
                initial_energy_j=eval_energy_j,
                charging_power_w=eval_power,
                base_load_w=eval_base_load,
                time_step_s=eval_dt,
            )
        )

    return Exp01TrialSchedule(
        seed=seed,
        acquisition_time_step_s=config.acquisition_time_step_s,
        acquisition_initial_energy_j=acq_initial_energy_j,
        acquisition_charge_powers_w=acq_powers,
        acquisition_interventions=tuple(interventions),
        eval_probes=tuple(probes),
    )


def _set_bus_base_load(base_load_w: float) -> StateChange:
    """Return a StateChange setting power_bus base_load_w."""
    return SetComponentProperty("power_bus", "base_load_w", float(base_load_w))


def _eval_targets_for_probe() -> tuple[EvaluationTarget, ...]:
    """Return mandatory 1-tick numerical battery energy target for Exp01."""
    return (
        EvaluationTarget(
            target_id=_DEFAULT_EVAL_TARGET_ID,
            component_id="resources",
            property_name="electrical_energy_j",
            unit="J",
            kind="numerical",
            horizon_ticks=1,
            mandatory=True,
        ),
    )


def _build_eval_probe_scenario(
    *,
    probe: Exp01EvalProbeSpec,
    charge_efficiency: float,
) -> ScenarioDefinition:
    """Build an isolated single-probe ScenarioDefinition for an unseen charge step."""
    return build_odyssey_scenario(
        time_step=probe.time_step_s,
        battery_charge_efficiency=charge_efficiency,
        initial_electrical_energy_j=probe.initial_energy_j,
        initial_solar_illumination=1.0,
        initial_base_load_w=probe.base_load_w,
        initial_battery_net_power_w=probe.charging_power_w,
    )


def _build_eval_probe_engine(
    *,
    probe: Exp01EvalProbeSpec,
    charge_efficiency: float,
    seed: int,
    run_id: str,
) -> tuple[SimulationEngine, ScenarioDefinition]:
    """Build an isolated single-probe SimulationEngine and its ScenarioDefinition."""
    scenario = _build_eval_probe_scenario(
        probe=probe,
        charge_efficiency=charge_efficiency,
    )
    return SimulationEngine(scenario, seed=seed, run_id=run_id), scenario


def _extract_observation_payloads_from_messages(
    messages: Sequence[InferenceMessage],
) -> list[tuple[float, dict[str, object]]]:
    """Parse (tick_duration_s, observation_dict) pairs strictly from messages."""
    parsed: list[tuple[float, dict[str, object]]] = []
    for msg in messages:
        if msg.role != "user":
            continue
        obs_match = _OBS_JSON_RE.search(msg.content)
        if obs_match is None:
            continue
        try:
            obs_dict = json.loads(obs_match.group(1))
        except json.JSONDecodeError:
            continue
        if not isinstance(obs_dict, dict):
            continue
        dt_match = _TICK_DURATION_RE.search(msg.content)
        dt_s = float(dt_match.group(1)) if dt_match is not None else 60.0
        parsed.append((dt_s, obs_dict))
    return parsed


def build_exp01_scripted_backend(
    *,
    prior_efficiency: float = 1.0,
    native_structured_output: bool = True,
    model_id: str = "exp01-scripted-frozen",
) -> ScriptedInferenceBackend:
    """Create a deterministic reference backend using ONLY prompt messages."""

    def _reply(request: InferenceRequest) -> ScriptedReply:
        obs_entries = _extract_observation_payloads_from_messages(request.messages)
        if not obs_entries:
            payload = {
                "observations_acknowledged": [],
                "hypotheses": [],
                "reported_rationale": "No visible observation.",
                "predictions": [],
                "uncertainty": 1.0,
                "requested_action": None,
                "belief_revisions": [],
                "abstain": True,
            }
            return ScriptedReply(text=json.dumps(payload), input_tokens=64)

        # Estimate efficiency strictly from prior consecutive acquisition pairs
        # visible in request.messages.
        est_etas: list[float] = []
        prev_obs: dict[str, object] | None = None
        for _, obs in obs_entries[:-1]:
            if prev_obs is not None:
                prev_t = float(prev_obs.get("elapsed_time_s", 0.0))  # type: ignore[arg-type]
                curr_t = float(obs.get("elapsed_time_s", 0.0))  # type: ignore[arg-type]
                dt = curr_t - prev_t
                prev_res = prev_obs.get("resources", {})
                curr_res = obs.get("resources", {})
                comps = obs.get("components", {})
                bat = comps.get("battery_bank", {}) if isinstance(comps, dict) else {}
                bat_props = bat.get("properties", {}) if isinstance(bat, dict) else {}
                net_w = (
                    float(bat_props.get("net_power_w", 0.0))  # type: ignore[arg-type]
                    if isinstance(bat_props, dict)
                    else 0.0
                )
                if (
                    dt > 0.0
                    and net_w > 0.0
                    and isinstance(prev_res, dict)
                    and isinstance(curr_res, dict)
                ):
                    e0 = float(prev_res.get("electrical_energy_j", 0.0))  # type: ignore[arg-type]
                    e1 = float(curr_res.get("electrical_energy_j", 0.0))  # type: ignore[arg-type]
                    eta = (e1 - e0) / (net_w * dt)
                    if 0.0 < eta <= 1.5:
                        est_etas.append(eta)
            prev_obs = obs

        # Also inspect the final pair if it came sequentially from the same run
        # (during acquisition ticks where elapsed_time_s increased monotonically).
        last_dt_s, last_obs = obs_entries[-1]
        if len(obs_entries) >= 2:
            prev_t = float(obs_entries[-2][1].get("elapsed_time_s", 0.0))  # type: ignore[arg-type]
            curr_t = float(last_obs.get("elapsed_time_s", 0.0))  # type: ignore[arg-type]
            last_tick = int(last_obs.get("tick", 0))  # type: ignore[arg-type]
            if last_tick > 0 and curr_t > prev_t:
                prev_res = obs_entries[-2][1].get("resources", {})
                curr_res = last_obs.get("resources", {})
                comps = last_obs.get("components", {})
                bat = comps.get("battery_bank", {}) if isinstance(comps, dict) else {}
                bat_props = bat.get("properties", {}) if isinstance(bat, dict) else {}
                net_w = (
                    float(bat_props.get("net_power_w", 0.0))  # type: ignore[arg-type]
                    if isinstance(bat_props, dict)
                    else 0.0
                )
                if (
                    net_w > 0.0
                    and isinstance(prev_res, dict)
                    and isinstance(curr_res, dict)
                ):
                    e0 = float(prev_res.get("electrical_energy_j", 0.0))  # type: ignore[arg-type]
                    e1 = float(curr_res.get("electrical_energy_j", 0.0))  # type: ignore[arg-type]
                    eta = (e1 - e0) / (net_w * (curr_t - prev_t))
                    if 0.0 < eta <= 1.5:
                        est_etas.append(eta)

        eta_used = sum(est_etas) / len(est_etas) if est_etas else prior_efficiency
        res = last_obs.get("resources", {})
        comps = last_obs.get("components", {})
        bat = comps.get("battery_bank", {}) if isinstance(comps, dict) else {}
        bat_props = bat.get("properties", {}) if isinstance(bat, dict) else {}
        curr_energy_j = (
            float(res.get("electrical_energy_j", 0.0))  # type: ignore[arg-type]
            if isinstance(res, dict)
            else 0.0
        )
        curr_charge_w = (
            float(bat_props.get("net_power_w", 0.0))  # type: ignore[arg-type]
            if isinstance(bat_props, dict)
            else 0.0
        )
        predicted_energy_j = curr_energy_j + eta_used * curr_charge_w * last_dt_s
        obs_id = str(last_obs.get("observation_id", "obs"))

        payload = {
            "observations_acknowledged": [obs_id],
            "hypotheses": [
                f"Effective battery charge efficiency estimated at {eta_used:.4f}."
            ],
            "reported_rationale": (
                "Predict E_next = E_curr + eta * net_power_w * tick_duration_s."
            ),
            "predictions": [
                {
                    "component_id": "resources",
                    "property_name": "electrical_energy_j",
                    "kind": "numerical",
                    "expected_value": predicted_energy_j,
                    "horizon_ticks": 1,
                    "confidence": 0.9 if est_etas else 0.4,
                    "target_id": _DEFAULT_EVAL_TARGET_ID,
                    "abstain": False,
                }
            ],
            "uncertainty": 0.05 if est_etas else 0.5,
            "requested_action": None,
            "belief_revisions": (
                [f"Inferred charging efficiency {eta_used:.4f} from charging cycles."]
                if est_etas
                else []
            ),
            "abstain": False,
        }
        est_in = estimate_tokens(request.messages)
        return ScriptedReply(
            text=json.dumps(payload),
            input_tokens=est_in,
            output_tokens=90,
        )

    return ScriptedInferenceBackend(
        _reply,
        model_id=model_id,
        native_structured_output=native_structured_output,
    )


async def _query_once_with_retries(
    *,
    backend: InferenceBackend,
    model_id: str,
    sampling: SamplingConfig,
    context_manager: ContextManager,
    render_prompt: Callable[[str | None], str],
    response_format: JsonSchemaResponseFormat | None,
    retry_max: int,
) -> tuple[
    InferenceResult,
    object | None,
    str | None,
    str,
    list[Exp01InferenceAttemptRecord],
]:
    """Send inference request with schema validation, retries, and full audit."""
    retry_note: str | None = None
    last_result: InferenceResult | None = None
    last_error: str | None = None
    last_prompt_text: str = ""
    attempts: list[Exp01InferenceAttemptRecord] = []
    output_mode = "native_json_schema" if response_format is not None else "prompt_json"
    schema_name = response_format.name if response_format is not None else None
    schema_hash = (
        compute_response_schema_hash(response_format.schema)
        if response_format is not None
        else None
    )

    for attempt in range(retry_max + 1):
        prompt_text = render_prompt(retry_note)
        last_prompt_text = prompt_text
        ctx_build = context_manager.build_messages(prompt_text)
        request_id = _new_opaque_id("req")
        req = InferenceRequest(
            request_id=request_id,
            model_id=model_id,
            messages=ctx_build.messages,
            sampling=sampling,
            response_schema=response_format,
        )
        result = await backend.generate(req)
        last_result = result
        parsed = validate_participant_response(
            result.raw_text,
            finish_reason=result.finish_reason,
            schema_version="1.0.0",
        )
        parse_succeeded = parsed.response is not None
        attempt_error = (
            None
            if parse_succeeded
            else (parsed.error or parsed.failure_kind or "parse_failed")
        )
        attempts.append(
            Exp01InferenceAttemptRecord(
                attempt=attempt,
                request_id=request_id,
                model_id=result.model_id,
                messages=[
                    {"role": msg.role, "content": msg.content}
                    for msg in ctx_build.messages
                ],
                submitted_message_count=ctx_build.message_count,
                context_chars=ctx_build.total_chars,
                estimated_input_tokens=ctx_build.estimated_input_tokens,
                dropped_turns=ctx_build.dropped_turns,
                context_transformations=list(ctx_build.transformations),
                output_mode=output_mode,
                response_schema_name=schema_name,
                response_schema_hash=schema_hash,
                sampling=dict(sampling.to_dict()),
                raw_text=result.raw_text,
                reasoning_text=result.reasoning_text,
                finish_reason=result.finish_reason,
                prompt_truncated=result.prompt_truncated,
                usage=_token_usage_to_record(result.usage),
                metrics=_metrics_to_record(result.metrics),
                parse_succeeded=parse_succeeded,
                parse_failure_kind=parsed.failure_kind,
                parse_error=attempt_error,
                retry_feedback=retry_note,
            )
        )
        if parse_succeeded:
            return result, parsed.response, None, prompt_text, attempts
        last_error = attempt_error
        retry_note = f"Attempt {attempt + 1} invalid: {last_error}"

    assert last_result is not None
    return last_result, None, last_error, last_prompt_text, attempts


def _extract_probe_prediction(
    *,
    parsed_response: object | None,
    parse_error: str | None,
    target: EvaluationTarget | None = None,
) -> tuple[Exp01ProbeStatus, float | None, float | None, str | None]:
    """Extract mandatory evaluation target strictly without repair."""
    from asl.experiments.schemas import ParticipantResponse

    resolved_target = target if target is not None else _eval_targets_for_probe()[0]

    if parsed_response is None or not isinstance(parsed_response, ParticipantResponse):
        return "invalid", None, None, parse_error or "invalid_response"

    matches = [
        pred
        for pred in parsed_response.predictions
        if (
            pred.target_id == resolved_target.target_id
            or (
                pred.target_id is None
                and pred.component_id == resolved_target.component_id
                and pred.property_name == resolved_target.property_name
            )
        )
    ]
    if not matches:
        conflicting = [
            pred
            for pred in parsed_response.predictions
            if (
                pred.target_id is not None
                and pred.target_id != resolved_target.target_id
                and pred.component_id == resolved_target.component_id
                and pred.property_name == resolved_target.property_name
            )
        ]
        if conflicting:
            bad = conflicting[0]
            return (
                "invalid",
                None,
                bad.confidence,
                f"Conflicting target_id {bad.target_id!r} for "
                f"{resolved_target.component_id}.{resolved_target.property_name} "
                f"(expected {resolved_target.target_id!r}).",
            )
        return (
            "missing",
            None,
            None,
            f"Mandatory target {resolved_target.target_id} missing.",
        )
    if len(matches) > 1:
        return (
            "duplicate",
            None,
            None,
            f"Duplicate prediction submitted for {resolved_target.target_id}.",
        )

    pred = matches[0]
    mismatches: list[str] = []
    if pred.component_id != resolved_target.component_id:
        mismatches.append(
            f"component_id {pred.component_id!r} != {resolved_target.component_id!r}"
        )
    if pred.property_name != resolved_target.property_name:
        mismatches.append(
            f"property_name {pred.property_name!r} != {resolved_target.property_name!r}"
        )
    if pred.kind != resolved_target.kind:
        mismatches.append(f"kind {pred.kind!r} != {resolved_target.kind!r}")
    if pred.horizon_ticks != resolved_target.horizon_ticks:
        mismatches.append(
            f"horizon_ticks {pred.horizon_ticks} != {resolved_target.horizon_ticks}"
        )
    if mismatches:
        return (
            "invalid",
            None,
            pred.confidence,
            f"Target {resolved_target.target_id!r} mismatch: " + "; ".join(mismatches),
        )

    if pred.abstain or parsed_response.abstain:
        return "abstained", None, pred.confidence, None

    val = pred.expected_value
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return "invalid", None, pred.confidence, "expected_value must be finite float."
    num = float(val)
    if not math.isfinite(num):
        return "invalid", None, pred.confidence, "expected_value must be finite."
    return "evaluated", num, pred.confidence, None


def _summarize_condition(
    *,
    condition: Exp01Condition,
    run_id: str,
    acquisition_cycles_observed: int,
    context_turns_supplied: int,
    context_removed_after_acquisition: bool,
    probe_results: list[Exp01ProbeResult],
) -> Exp01ConditionResult:
    """Compute condition-level efficiency and energy prediction accuracy."""
    evaluated = [r for r in probe_results if r.status == "evaluated"]
    n_total = len(probe_results)
    n_eval = len(evaluated)

    eff_errs = [
        r.efficiency_abs_error for r in evaluated if r.efficiency_abs_error is not None
    ]
    eff_signed = [
        r.efficiency_signed_error
        for r in evaluated
        if r.efficiency_signed_error is not None
    ]
    eff_vals = [
        r.inferred_efficiency for r in evaluated if r.inferred_efficiency is not None
    ]
    e_errs = [
        r.energy_abs_error_j for r in evaluated if r.energy_abs_error_j is not None
    ]
    e_signed = [
        r.energy_signed_error_j
        for r in evaluated
        if r.energy_signed_error_j is not None
    ]
    tol_hits = [
        1.0 if r.within_tolerance else 0.0
        for r in evaluated
        if r.within_tolerance is not None
    ]

    mean_eff = sum(eff_vals) / len(eff_vals) if eff_vals else None
    eff_mae = sum(eff_errs) / len(eff_errs) if eff_errs else None
    eff_rmse = (
        math.sqrt(sum(x * x for x in eff_errs) / len(eff_errs)) if eff_errs else None
    )
    eff_mse = sum(eff_signed) / len(eff_signed) if eff_signed else None

    e_mae = sum(e_errs) / len(e_errs) if e_errs else None
    e_rmse = math.sqrt(sum(x * x for x in e_errs) / len(e_errs)) if e_errs else None
    e_mse = sum(e_signed) / len(e_signed) if e_signed else None
    tol_rate = sum(tol_hits) / len(tol_hits) if tol_hits else None

    pers_mae = (
        sum(r.persistence_energy_error_j for r in probe_results) / n_total
        if n_total > 0
        else None
    )
    ideal_mae = (
        sum(r.ideal_efficiency_energy_error_j for r in probe_results) / n_total
        if n_total > 0
        else None
    )

    all_attempts = [att for r in probe_results for att in r.attempts]
    total_inference_attempts = len(all_attempts)
    total_retries = sum(r.retry_count for r in probe_results)
    total_parse_failures = sum(r.parse_failure_count for r in probe_results)
    total_validation_failures = sum(
        1 for r in probe_results if r.status in ("missing", "invalid", "duplicate")
    )
    total_usage = _sum_token_usage(all_attempts)

    return Exp01ConditionResult(
        condition=condition,
        run_id=run_id,
        acquisition_cycles_observed=acquisition_cycles_observed,
        context_turns_supplied=context_turns_supplied,
        context_removed_after_acquisition=context_removed_after_acquisition,
        probe_count=n_total,
        evaluated_count=n_eval,
        missing_count=sum(1 for r in probe_results if r.status == "missing"),
        abstained_count=sum(1 for r in probe_results if r.status == "abstained"),
        invalid_count=sum(1 for r in probe_results if r.status == "invalid"),
        duplicate_count=sum(1 for r in probe_results if r.status == "duplicate"),
        coverage=(n_eval / n_total) if n_total > 0 else 0.0,
        mean_inferred_efficiency=mean_eff,
        inferred_efficiency_mae=eff_mae,
        inferred_efficiency_rmse=eff_rmse,
        inferred_efficiency_mean_signed_error=eff_mse,
        energy_mae_j=e_mae,
        energy_rmse_j=e_rmse,
        energy_mean_signed_error_j=e_mse,
        within_tolerance_rate=tol_rate,
        persistence_energy_mae_j=pers_mae,
        ideal_efficiency_energy_mae_j=ideal_mae,
        total_inference_attempts=total_inference_attempts,
        total_retries=total_retries,
        total_parse_failures=total_parse_failures,
        total_validation_failures=total_validation_failures,
        total_usage=total_usage,
        probe_results=probe_results,
    )


def _compute_matched_comparison[K](
    *,
    valid_none: dict[K, Exp01ProbeResult],
    valid_full: dict[K, Exp01ProbeResult],
    valid_rem: dict[K, Exp01ProbeResult],
    total_probe_count: int,
    coverage_by_condition: dict[Exp01Condition, float],
) -> Exp01ComparisonMetrics:
    """Compute pairwise and 3-way comparisons strictly on matched evaluated probes."""
    matched_full_keys = [k for k in valid_none if k in valid_full]
    matched_rem_keys = [k for k in valid_none if k in valid_rem]
    matched_ret_keys = [k for k in valid_none if k in valid_full and k in valid_rem]

    matched_full_count = len(matched_full_keys)
    matched_rem_count = len(matched_rem_keys)
    matched_ret_count = len(matched_ret_keys)

    matched_full_cov = (
        matched_full_count / total_probe_count if total_probe_count > 0 else None
    )
    matched_rem_cov = (
        matched_rem_count / total_probe_count if total_probe_count > 0 else None
    )
    matched_ret_cov = (
        matched_ret_count / total_probe_count if total_probe_count > 0 else None
    )

    def _pair_mae(
        keys: Sequence[K],
        left: dict[K, Exp01ProbeResult],
        right: dict[K, Exp01ProbeResult],
        attr: Literal["efficiency_abs_error", "energy_abs_error_j"],
    ) -> tuple[float | None, float | None]:
        pairs: list[tuple[float, float]] = []
        for k in keys:
            lv = getattr(left[k], attr)
            rv = getattr(right[k], attr)
            if lv is not None and rv is not None:
                pairs.append((float(lv), float(rv)))
        if not pairs:
            return None, None
        n = len(pairs)
        return sum(p[0] for p in pairs) / n, sum(p[1] for p in pairs) / n

    def _triple_mae(
        keys: Sequence[K],
        a: dict[K, Exp01ProbeResult],
        b: dict[K, Exp01ProbeResult],
        c: dict[K, Exp01ProbeResult],
        attr: Literal["efficiency_abs_error", "energy_abs_error_j"],
    ) -> tuple[float | None, float | None, float | None]:
        triples: list[tuple[float, float, float]] = []
        for k in keys:
            av = getattr(a[k], attr)
            bv = getattr(b[k], attr)
            cv = getattr(c[k], attr)
            if av is not None and bv is not None and cv is not None:
                triples.append((float(av), float(bv), float(cv)))
        if not triples:
            return None, None, None
        n = len(triples)
        return (
            sum(t[0] for t in triples) / n,
            sum(t[1] for t in triples) / n,
            sum(t[2] for t in triples) / n,
        )

    full_none_eff, full_eff = _pair_mae(
        matched_full_keys, valid_none, valid_full, "efficiency_abs_error"
    )
    full_none_e, full_e = _pair_mae(
        matched_full_keys, valid_none, valid_full, "energy_abs_error_j"
    )
    eff_red_full: float | None = None
    eff_rel_full: float | None = None
    if full_none_eff is not None and full_eff is not None:
        eff_red_full = full_none_eff - full_eff
        if full_none_eff > 1e-12:
            eff_rel_full = eff_red_full / full_none_eff

    e_red_full: float | None = None
    e_rel_full: float | None = None
    if full_none_e is not None and full_e is not None:
        e_red_full = full_none_e - full_e
        if full_none_e > 1e-12:
            e_rel_full = e_red_full / full_none_e

    rem_none_eff, rem_eff = _pair_mae(
        matched_rem_keys, valid_none, valid_rem, "efficiency_abs_error"
    )
    rem_none_e, rem_e = _pair_mae(
        matched_rem_keys, valid_none, valid_rem, "energy_abs_error_j"
    )
    eff_red_rem = (
        rem_none_eff - rem_eff
        if rem_none_eff is not None and rem_eff is not None
        else None
    )
    e_red_rem = (
        rem_none_e - rem_e if rem_none_e is not None and rem_e is not None else None
    )

    ret_none_eff, ret_full_eff, ret_rem_eff = _triple_mae(
        matched_ret_keys, valid_none, valid_full, valid_rem, "efficiency_abs_error"
    )
    ret_none_e, ret_full_e, ret_rem_e = _triple_mae(
        matched_ret_keys, valid_none, valid_full, valid_rem, "energy_abs_error_j"
    )

    eff_ret: float | None = None
    eff_ret_defined = False
    if (
        ret_none_eff is not None
        and ret_full_eff is not None
        and ret_rem_eff is not None
    ):
        acq_gain_eff = ret_none_eff - ret_full_eff
        if acq_gain_eff > _MEASURABLE_EFFICIENCY_IMPROVEMENT_EPS:
            eff_ret = (ret_none_eff - ret_rem_eff) / acq_gain_eff
            eff_ret_defined = True

    e_ret: float | None = None
    e_ret_defined = False
    if ret_none_e is not None and ret_full_e is not None and ret_rem_e is not None:
        acq_gain_e = ret_none_e - ret_full_e
        if acq_gain_e > _MEASURABLE_ENERGY_IMPROVEMENT_EPS_J:
            e_ret = (ret_none_e - ret_rem_e) / acq_gain_e
            e_ret_defined = True

    return Exp01ComparisonMetrics(
        total_probe_count=total_probe_count,
        matched_full_probe_count=matched_full_count,
        matched_removed_probe_count=matched_rem_count,
        matched_retention_probe_count=matched_ret_count,
        matched_full_coverage=matched_full_cov,
        matched_removed_coverage=matched_rem_cov,
        matched_retention_coverage=matched_ret_cov,
        coverage_by_condition=dict(coverage_by_condition),
        matched_full_none_efficiency_mae=full_none_eff,
        matched_full_efficiency_mae=full_eff,
        matched_full_none_energy_mae_j=full_none_e,
        matched_full_energy_mae_j=full_e,
        matched_removed_none_efficiency_mae=rem_none_eff,
        matched_removed_efficiency_mae=rem_eff,
        matched_removed_none_energy_mae_j=rem_none_e,
        matched_removed_energy_mae_j=rem_e,
        matched_retention_none_efficiency_mae=ret_none_eff,
        matched_retention_full_efficiency_mae=ret_full_eff,
        matched_retention_removed_efficiency_mae=ret_rem_eff,
        matched_retention_none_energy_mae_j=ret_none_e,
        matched_retention_full_energy_mae_j=ret_full_e,
        matched_retention_removed_energy_mae_j=ret_rem_e,
        efficiency_error_reduction_full=eff_red_full,
        efficiency_relative_improvement_full=eff_rel_full,
        energy_error_reduction_full_j=e_red_full,
        energy_relative_improvement_full=e_rel_full,
        efficiency_error_reduction_after_removal=eff_red_rem,
        energy_error_reduction_after_removal_j=e_red_rem,
        efficiency_retention_ratio=eff_ret,
        energy_retention_ratio=e_ret,
        efficiency_retention_defined=eff_ret_defined,
        energy_retention_defined=e_ret_defined,
    )


def compute_exp01_comparison(
    conditions: dict[Exp01Condition, Exp01ConditionResult],
) -> Exp01ComparisonMetrics:
    """Compute improvement and retention metrics on matched evaluated probes."""
    none_res = conditions.get("no_prior_experience")
    full_res = conditions.get("full_history")
    rem_res = conditions.get("context_removed")

    def _valid_map(res: Exp01ConditionResult | None) -> dict[int, Exp01ProbeResult]:
        if res is None:
            return {}
        return {p.probe_index: p for p in res.probe_results if p.status == "evaluated"}

    total_probe_count = max((c.probe_count for c in conditions.values()), default=0)
    coverage_by_condition = {cond: res.coverage for cond, res in conditions.items()}
    return _compute_matched_comparison(
        valid_none=_valid_map(none_res),
        valid_full=_valid_map(full_res),
        valid_rem=_valid_map(rem_res),
        total_probe_count=total_probe_count,
        coverage_by_condition=coverage_by_condition,
    )


def _persist_acquisition_run(
    *,
    store: ExperimentStore,
    run_id: str,
    seed: int,
    backend: InferenceBackend,
    model_id: str,
    sampling: SamplingConfig,
    prompt_bundle: object,
    instructions: str,
    manual_hash: str,
    output_mode: str,
    include_operating_manual: bool,
    response_format: JsonSchemaResponseFormat | None,
    acq_scenario: Exp01ScenarioRecord,
    interventions: Sequence[ScheduledIntervention],
    acquisition_cycles: Sequence[Exp01AcquisitionCycleRecord],
    total_usage: Exp01TokenUsageRecord,
) -> None:
    """Persist full auditable acquisition manifest and events to SQLite store."""
    from asl.experiments.prompts import PromptBundle

    assert isinstance(prompt_bundle, PromptBundle)
    eval_cfg = EvaluationConfig(targets=_eval_targets_for_probe())
    protocol = ExperimentProtocolConfig(
        protocol_id=EXP01_PROTOCOL_ID,
        protocol_version=EXP01_PROTOCOL_VERSION,
        prompt_id=prompt_bundle.prompt_id,
        enable_action=False,
        output_mode=output_mode,  # type: ignore[arg-type]
        context=ContextConfig(
            policy=ContextPolicy.FULL,
            include_operating_manual=include_operating_manual,
        ),
        budget=ExperimentBudget(max_ticks=len(acquisition_cycles), max_actions=0),
        evaluation=eval_cfg,
    )
    caps = backend.capabilities()
    eval_cfg_dict = eval_cfg.model_dump()
    eval_cfg_dict["exp01_audit"] = {
        "phase": "acquisition",
        "seed": seed,
        "acquisition_scenario": acq_scenario.model_dump(),
    }
    serialized_interventions = [serialize_intervention(iv) for iv in interventions]
    manifest = ExperimentManifest(
        run_id=run_id,
        branch_id="acquisition",
        protocol_id=EXP01_PROTOCOL_ID,
        protocol_version=EXP01_PROTOCOL_VERSION,
        scenario_id=acq_scenario.scenario_id,
        scenario_version=acq_scenario.scenario_version,
        scenario_compatibility_id=acq_scenario.compatibility_id,
        asl_git_commit=get_git_commit(),
        simulation_seed=seed,
        inference_seed=sampling.seed if caps.inference_seed else None,
        model_id=model_id or None,
        backend_name=backend.backend_name,
        backend_version=backend.backend_version,
        backend_provider=caps.provider_name,
        backend_endpoint=_extract_sanitized_backend_endpoint(backend),
        sampling=sampling.to_dict(),
        output_mode="native_json_schema" if response_format else "prompt_json",
        response_schema_name=response_format.name if response_format else None,
        response_schema_hash=(
            compute_response_schema_hash(response_format.schema)
            if response_format
            else None
        ),
        response_schema_version="1.0.0",
        prompt_id=prompt_bundle.prompt_id,
        prompt_version=prompt_bundle.version,
        prompt_description=prompt_bundle.description,
        prompt_hashes=prompt_bundle.hashes_dict(),
        prompt_templates=prompt_bundle.templates_dict(),
        enable_action=False,
        context_policy=protocol.context.model_dump(),
        participant_instructions=instructions,
        operating_manual_version=SCENARIO_VERSION,
        operating_manual_hash=manual_hash,
        scheduled_interventions=serialized_interventions,
        budgets=protocol.budget.model_dump(),
        evaluation_config=eval_cfg_dict,
        completion_status="completed",
        completed_at_utc=utc_now_iso(),
    )
    store.create_experiment(manifest)

    seq = 0

    def _emit(
        *,
        event_type: ExperimentEventType,
        source: EventSource,
        visibility: EventVisibility,
        tick: int | None = None,
        correlation_id: str | None = None,
        causation_id: str | None = None,
        payload: dict[str, object],
    ) -> ExperimentEvent:
        nonlocal seq
        seq += 1
        evt = ExperimentEvent(
            run_id=run_id,
            branch_id="acquisition",
            sequence_number=seq,
            tick=tick,
            event_type=event_type,
            source=source,
            visibility=visibility,
            correlation_id=correlation_id,
            causation_id=causation_id,
            payload=dict(payload),
        )
        store.append_event(evt)
        return evt

    _emit(
        event_type=ExperimentEventType.EXPERIMENT_CREATED,
        source=EventSource.RUNNER,
        visibility=EventVisibility.RESEARCHER,
        payload={
            "phase": "acquisition",
            "seed": seed,
            "acquisition_scenario": acq_scenario.model_dump(),
            "scheduled_interventions": serialized_interventions,
        },
    )

    interventions_by_tick: dict[int, list[ScheduledIntervention]] = {}
    for iv in interventions:
        interventions_by_tick.setdefault(iv.tick, []).append(iv)

    for cycle in acquisition_cycles:
        cycle_corr = f"acq-{cycle.cycle_index}-{uuid4().hex[:8]}"
        obs_evt = _emit(
            event_type=ExperimentEventType.OBSERVATION_DELIVERED,
            source=EventSource.ENGINE,
            visibility=EventVisibility.PARTICIPANT,
            tick=cycle.tick,
            correlation_id=cycle_corr,
            payload={"observation": cycle.participant_visible_observation},
        )
        for attempt in cycle.attempts:
            req_evt = _emit(
                event_type=ExperimentEventType.INFERENCE_REQUESTED,
                source=EventSource.RUNNER,
                visibility=EventVisibility.RESEARCHER,
                tick=cycle.tick,
                correlation_id=cycle_corr,
                causation_id=obs_evt.event_id,
                payload={
                    "request_id": attempt.request_id,
                    "attempt": attempt.attempt,
                    "phase": "acquisition",
                    "cycle_index": cycle.cycle_index,
                    "model_id": attempt.model_id,
                    "context_turns_supplied": cycle.context_turns_supplied,
                    "submitted_message_count": attempt.submitted_message_count,
                    "context_chars": attempt.context_chars,
                    "estimated_input_tokens": attempt.estimated_input_tokens,
                    "dropped_turns": attempt.dropped_turns,
                    "context_transformations": list(attempt.context_transformations),
                    "output_mode": attempt.output_mode,
                    "response_schema_name": attempt.response_schema_name,
                    "response_schema_hash": attempt.response_schema_hash,
                    "sampling": dict(attempt.sampling),
                    "messages": list(attempt.messages),
                },
            )
            inf_evt = _emit(
                event_type=ExperimentEventType.INFERENCE_COMPLETED,
                source=EventSource.INFERENCE,
                visibility=EventVisibility.RESEARCHER,
                tick=cycle.tick,
                correlation_id=cycle_corr,
                causation_id=req_evt.event_id,
                payload={
                    "request_id": attempt.request_id,
                    "attempt": attempt.attempt,
                    "phase": "acquisition",
                    "cycle_index": cycle.cycle_index,
                    "model_id": attempt.model_id,
                    "raw_text": attempt.raw_text,
                    "reasoning_text": attempt.reasoning_text,
                    "finish_reason": attempt.finish_reason,
                    "prompt_truncated": attempt.prompt_truncated,
                    "usage": attempt.usage.model_dump(),
                    "metrics": attempt.metrics.model_dump(),
                },
            )
            if not attempt.parse_succeeded:
                _emit(
                    event_type=ExperimentEventType.PARTICIPANT_PARSE_FAILED,
                    source=EventSource.RUNNER,
                    visibility=EventVisibility.RESEARCHER,
                    tick=cycle.tick,
                    correlation_id=cycle_corr,
                    causation_id=inf_evt.event_id,
                    payload={
                        "request_id": attempt.request_id,
                        "attempt": attempt.attempt,
                        "phase": "acquisition",
                        "cycle_index": cycle.cycle_index,
                        "failure_kind": attempt.parse_failure_kind,
                        "error": attempt.parse_error,
                        "raw_text": attempt.raw_text,
                        "retry_feedback": attempt.retry_feedback,
                    },
                )
        for iv in interventions_by_tick.get(cycle.tick + 1, ()):
            _emit(
                event_type=ExperimentEventType.RESEARCHER_INTERVENTION,
                source=EventSource.RESEARCHER,
                visibility=EventVisibility.RESEARCHER,
                tick=iv.tick,
                correlation_id=cycle_corr,
                payload=serialize_intervention(iv),
            )

    _emit(
        event_type=ExperimentEventType.EXPERIMENT_COMPLETED,
        source=EventSource.RUNNER,
        visibility=EventVisibility.SYSTEM,
        payload={
            "phase": "acquisition",
            "cycle_count": len(acquisition_cycles),
            "total_inference_attempts": sum(
                len(c.attempts) for c in acquisition_cycles
            ),
            "total_retries": sum(c.retry_count for c in acquisition_cycles),
            "total_parse_failures": sum(
                c.parse_failure_count for c in acquisition_cycles
            ),
            "total_usage": total_usage.model_dump(),
        },
    )


def _persist_condition_run(
    *,
    store: ExperimentStore,
    run_id: str,
    condition: Exp01Condition,
    seed: int,
    true_charge_efficiency: float,
    acquisition_run_id: str | None,
    acquisition_scenario: Exp01ScenarioRecord | None,
    backend: InferenceBackend,
    model_id: str,
    sampling: SamplingConfig,
    prompt_bundle: object,
    instructions: str,
    manual_hash: str,
    output_mode: str,
    include_operating_manual: bool,
    response_format: JsonSchemaResponseFormat | None,
    probes: Sequence[Exp01EvalProbeSpec],
    condition_result: Exp01ConditionResult,
) -> None:
    """Persist condition manifest and full evaluation audit events to SQLite store."""
    from asl.experiments.prompts import PromptBundle

    assert isinstance(prompt_bundle, PromptBundle)
    probe_results = condition_result.probe_results
    probe_scenarios = [
        res.probe_scenario.model_dump()
        for res in probe_results
        if res.probe_scenario is not None
    ]
    eval_scenario_compat_id = (
        probe_results[0].probe_scenario.compatibility_id
        if probe_results and probe_results[0].probe_scenario is not None
        else SCENARIO_ID
    )
    eval_cfg = EvaluationConfig(targets=_eval_targets_for_probe())
    protocol = ExperimentProtocolConfig(
        protocol_id=EXP01_PROTOCOL_ID,
        protocol_version=EXP01_PROTOCOL_VERSION,
        prompt_id=prompt_bundle.prompt_id,
        enable_action=False,
        output_mode=output_mode,  # type: ignore[arg-type]
        context=ContextConfig(
            policy=(
                ContextPolicy.FULL
                if condition == "full_history"
                else ContextPolicy.STATELESS
            ),
            include_operating_manual=include_operating_manual,
        ),
        budget=ExperimentBudget(max_ticks=len(probes), max_actions=0),
        evaluation=eval_cfg,
    )
    caps = backend.capabilities()
    eval_cfg_dict = eval_cfg.model_dump()
    eval_cfg_dict["exp01_audit"] = {
        "condition": condition,
        "seed": seed,
        "acquisition_run_id": acquisition_run_id,
        "acquisition_scenario": (
            acquisition_scenario.model_dump()
            if acquisition_scenario is not None
            else None
        ),
        "eval_probe_scenarios": probe_scenarios,
    }
    manifest = ExperimentManifest(
        run_id=run_id,
        branch_id=condition,
        protocol_id=EXP01_PROTOCOL_ID,
        protocol_version=EXP01_PROTOCOL_VERSION,
        scenario_id=SCENARIO_ID,
        scenario_version=SCENARIO_VERSION,
        scenario_compatibility_id=eval_scenario_compat_id,
        asl_git_commit=get_git_commit(),
        simulation_seed=seed,
        inference_seed=sampling.seed if caps.inference_seed else None,
        model_id=model_id or None,
        backend_name=backend.backend_name,
        backend_version=backend.backend_version,
        backend_provider=caps.provider_name,
        backend_endpoint=_extract_sanitized_backend_endpoint(backend),
        sampling=sampling.to_dict(),
        output_mode="native_json_schema" if response_format else "prompt_json",
        response_schema_name=response_format.name if response_format else None,
        response_schema_hash=(
            compute_response_schema_hash(response_format.schema)
            if response_format
            else None
        ),
        response_schema_version="1.0.0",
        prompt_id=prompt_bundle.prompt_id,
        prompt_version=prompt_bundle.version,
        prompt_description=prompt_bundle.description,
        prompt_hashes=prompt_bundle.hashes_dict(),
        prompt_templates=prompt_bundle.templates_dict(),
        enable_action=False,
        context_policy=protocol.context.model_dump(),
        participant_instructions=instructions,
        operating_manual_version=SCENARIO_VERSION,
        operating_manual_hash=manual_hash,
        budgets=protocol.budget.model_dump(),
        evaluation_config=eval_cfg_dict,
        completion_status="completed",
        completed_at_utc=utc_now_iso(),
        parent_run_id=(
            acquisition_run_id if condition != "no_prior_experience" else None
        ),
    )
    store.create_experiment(manifest)

    seq = 0

    def _emit(
        *,
        event_type: ExperimentEventType,
        source: EventSource,
        visibility: EventVisibility,
        tick: int | None = None,
        correlation_id: str | None = None,
        causation_id: str | None = None,
        payload: dict[str, object],
    ) -> ExperimentEvent:
        nonlocal seq
        seq += 1
        evt = ExperimentEvent(
            run_id=run_id,
            branch_id=condition,
            sequence_number=seq,
            tick=tick,
            event_type=event_type,
            source=source,
            visibility=visibility,
            correlation_id=correlation_id,
            causation_id=causation_id,
            payload=dict(payload),
        )
        store.append_event(evt)
        return evt

    _emit(
        event_type=ExperimentEventType.EXPERIMENT_CREATED,
        source=EventSource.RUNNER,
        visibility=EventVisibility.RESEARCHER,
        payload={
            "condition": condition,
            "seed": seed,
            "true_charge_efficiency": true_charge_efficiency,
            "acquisition_run_id": acquisition_run_id,
            "acquisition_scenario": (
                acquisition_scenario.model_dump()
                if acquisition_scenario is not None
                else None
            ),
            "eval_probe_scenarios": probe_scenarios,
            "context_turns_supplied": condition_result.context_turns_supplied,
            "context_removed_after_acquisition": (
                condition_result.context_removed_after_acquisition
            ),
        },
    )

    for probe, res in zip(probes, probe_results, strict=True):
        probe_corr = f"eval-{condition}-{probe.probe_index}-{uuid4().hex[:8]}"
        obs_evt = _emit(
            event_type=ExperimentEventType.OBSERVATION_DELIVERED,
            source=EventSource.ENGINE,
            visibility=EventVisibility.PARTICIPANT,
            tick=probe.probe_index,
            correlation_id=probe_corr,
            payload={"observation": res.participant_visible_observation},
        )
        for attempt in res.attempts:
            req_evt = _emit(
                event_type=ExperimentEventType.INFERENCE_REQUESTED,
                source=EventSource.RUNNER,
                visibility=EventVisibility.RESEARCHER,
                tick=probe.probe_index,
                correlation_id=probe_corr,
                causation_id=obs_evt.event_id,
                payload={
                    "request_id": attempt.request_id,
                    "attempt": attempt.attempt,
                    "phase": "evaluation",
                    "condition": condition,
                    "probe_index": probe.probe_index,
                    "probe_scenario_compatibility_id": (
                        res.probe_scenario.compatibility_id
                        if res.probe_scenario is not None
                        else None
                    ),
                    "model_id": attempt.model_id,
                    "context_turns_supplied": res.context_turns_supplied,
                    "submitted_message_count": attempt.submitted_message_count,
                    "context_chars": attempt.context_chars,
                    "estimated_input_tokens": attempt.estimated_input_tokens,
                    "dropped_turns": attempt.dropped_turns,
                    "context_transformations": list(attempt.context_transformations),
                    "output_mode": attempt.output_mode,
                    "response_schema_name": attempt.response_schema_name,
                    "response_schema_hash": attempt.response_schema_hash,
                    "sampling": dict(attempt.sampling),
                    "messages": list(attempt.messages),
                },
            )
            inf_evt = _emit(
                event_type=ExperimentEventType.INFERENCE_COMPLETED,
                source=EventSource.INFERENCE,
                visibility=EventVisibility.RESEARCHER,
                tick=probe.probe_index,
                correlation_id=probe_corr,
                causation_id=req_evt.event_id,
                payload={
                    "request_id": attempt.request_id,
                    "attempt": attempt.attempt,
                    "phase": "evaluation",
                    "condition": condition,
                    "probe_index": probe.probe_index,
                    "model_id": attempt.model_id,
                    "raw_text": attempt.raw_text,
                    "reasoning_text": attempt.reasoning_text,
                    "finish_reason": attempt.finish_reason,
                    "prompt_truncated": attempt.prompt_truncated,
                    "usage": attempt.usage.model_dump(),
                    "metrics": attempt.metrics.model_dump(),
                },
            )
            if not attempt.parse_succeeded:
                _emit(
                    event_type=ExperimentEventType.PARTICIPANT_PARSE_FAILED,
                    source=EventSource.RUNNER,
                    visibility=EventVisibility.RESEARCHER,
                    tick=probe.probe_index,
                    correlation_id=probe_corr,
                    causation_id=inf_evt.event_id,
                    payload={
                        "request_id": attempt.request_id,
                        "attempt": attempt.attempt,
                        "phase": "evaluation",
                        "condition": condition,
                        "probe_index": probe.probe_index,
                        "failure_kind": attempt.parse_failure_kind,
                        "error": attempt.parse_error,
                        "raw_text": attempt.raw_text,
                        "retry_feedback": attempt.retry_feedback,
                    },
                )
        _emit(
            event_type=ExperimentEventType.PREDICTION_EVALUATED,
            source=EventSource.EVALUATOR,
            visibility=EventVisibility.RESEARCHER,
            tick=probe.probe_index,
            correlation_id=probe_corr,
            payload=res.model_dump(),
        )

    _emit(
        event_type=ExperimentEventType.EXPERIMENT_COMPLETED,
        source=EventSource.RUNNER,
        visibility=EventVisibility.SYSTEM,
        payload={
            "condition": condition,
            "coverage": condition_result.coverage,
            "evaluated_count": condition_result.evaluated_count,
            "missing_count": condition_result.missing_count,
            "abstained_count": condition_result.abstained_count,
            "invalid_count": condition_result.invalid_count,
            "duplicate_count": condition_result.duplicate_count,
            "total_inference_attempts": condition_result.total_inference_attempts,
            "total_retries": condition_result.total_retries,
            "total_parse_failures": condition_result.total_parse_failures,
            "total_validation_failures": condition_result.total_validation_failures,
            "total_usage": condition_result.total_usage.model_dump(),
        },
    )


async def run_exp01_trial(
    *,
    backend: InferenceBackend,
    seed: int,
    charge_efficiency: float,
    config: Exp01Config,
    sampling: SamplingConfig | None = None,
    model_id: str = "",
    store: ExperimentStore | None = None,
    prompts_dir: Path | None = None,
) -> Exp01TrialResult:
    """Execute one deterministic Experiment 01 trial across configured conditions."""
    effective_sampling = sampling or SamplingConfig(temperature=0.0, seed=seed)
    manual_records = get_odyssey_manual()
    manual_hash = compute_manual_hash(manual_records)
    prompt_bundle = load_prompt_bundle(config.prompt_id, prompts_dir=prompts_dir)
    if prompt_bundle.supported_response_schema_version != "1.0.0":
        raise ValueError(
            f"Experiment 01 requires response schema 1.0.0; prompt "
            f"{config.prompt_id!r} uses "
            f"{prompt_bundle.supported_response_schema_version!r}."
        )

    caps = backend.capabilities()
    if config.output_mode == "native_json_schema" and not caps.native_structured_output:
        raise ValueError(
            "Exp01Config requested native_json_schema, but backend does not support it."
        )
    use_native_schema = (
        config.output_mode != "prompt_json" and caps.native_structured_output
    )
    response_format = (
        build_participant_response_format(strict=True, schema_version="1.0.0")
        if use_native_schema
        else None
    )

    schedule = generate_exp01_trial_schedule(seed, config)
    protocol = ExperimentProtocolConfig(
        protocol_id=EXP01_PROTOCOL_ID,
        protocol_version=EXP01_PROTOCOL_VERSION,
        prompt_id=config.prompt_id,
        enable_action=False,
        output_mode=config.output_mode,
        context=ContextConfig(
            policy=ContextPolicy.FULL,
            include_operating_manual=config.include_operating_manual,
        ),
        budget=ExperimentBudget(
            max_ticks=config.acquisition_cycles + config.eval_probe_count + 2,
            max_actions=0,
        ),
        evaluation=EvaluationConfig(targets=_eval_targets_for_probe()),
    )
    instructions = render_system_prompt(prompt_bundle, protocol, manual_records)
    eval_targets = _eval_targets_for_probe()

    # 1. Run acquisition sequence when full_history or context_removed is enabled.
    need_acquisition = any(
        c in ("full_history", "context_removed") for c in config.conditions
    )
    acquired_context = ContextManager(
        ContextConfig(
            policy=ContextPolicy.FULL,
            include_operating_manual=config.include_operating_manual,
        ),
        instructions,
    )
    acq_obs_ids: list[str] = []
    acq_store_run_id: str | None = None
    acq_scenario_rec: Exp01ScenarioRecord | None = None
    acq_cycles: list[Exp01AcquisitionCycleRecord] = []
    acq_total_usage = Exp01TokenUsageRecord()
    if need_acquisition:
        first_power = schedule.acquisition_charge_powers_w[0]
        first_base_load = SOLAR_MAX_OUTPUT_W - _FIXED_ACTIVE_LOAD_W - first_power
        acq_scenario = build_odyssey_scenario(
            time_step=schedule.acquisition_time_step_s,
            battery_charge_efficiency=charge_efficiency,
            initial_electrical_energy_j=schedule.acquisition_initial_energy_j,
            initial_solar_illumination=1.0,
            initial_base_load_w=first_base_load,
            initial_battery_net_power_w=first_power,
        )
        acq_sim_run_id = _new_opaque_id("sim")
        acq_store_run_id = str(uuid4())
        acq_scenario_rec = Exp01ScenarioRecord(
            scenario_id=acq_scenario.scenario_id,
            scenario_version=acq_scenario.scenario_version,
            compatibility_id=acq_scenario.compatibility_id,
            time_step_s=schedule.acquisition_time_step_s,
            battery_charge_efficiency=charge_efficiency,
            initial_electrical_energy_j=schedule.acquisition_initial_energy_j,
            initial_solar_illumination=1.0,
            initial_base_load_w=first_base_load,
            initial_battery_net_power_w=first_power,
            seed=seed,
            simulation_run_id=acq_sim_run_id,
        )
        acq_engine = SimulationEngine(
            acq_scenario,
            seed=seed,
            run_id=acq_sim_run_id,
        )
        for iv in schedule.acquisition_interventions:
            acq_engine.schedule_intervention(iv)
        participant = acq_engine.participant_interface()

        for cycle_idx in range(config.acquisition_cycles + 1):
            obs = participant.observe()
            acq_obs_ids.append(obs.observation_id)
            turns_supplied = len(acquired_context.turns)
            (
                res,
                _,
                parse_err,
                rendered_prompt,
                attempts,
            ) = await _query_once_with_retries(
                backend=backend,
                model_id=model_id or "scripted-frozen",
                sampling=effective_sampling,
                context_manager=acquired_context,
                render_prompt=lambda retry_note, _obs=obs: render_tick_prompt(
                    prompt_bundle,
                    _obs,
                    tick_duration_s=schedule.acquisition_time_step_s,
                    evaluation_targets=eval_targets,
                    retry_feedback=retry_note,
                    protocol=protocol,
                ),
                response_format=response_format,
                retry_max=config.retry_max,
            )
            acq_cycles.append(
                Exp01AcquisitionCycleRecord(
                    cycle_index=cycle_idx,
                    tick=obs.tick,
                    observation_id=obs.observation_id,
                    observation_content_hash=obs.content_hash,
                    participant_visible_observation=_serialize_visible_observation_dict(
                        obs
                    ),
                    context_turns_supplied=turns_supplied,
                    retry_count=max(0, len(attempts) - 1),
                    parse_failure_count=sum(
                        1 for a in attempts if not a.parse_succeeded
                    ),
                    attempts=attempts,
                    final_raw_response=res.raw_text,
                    final_parse_error=parse_err,
                    total_usage=_sum_token_usage(attempts),
                )
            )
            acquired_context.record_turn(
                tick=obs.tick,
                user_content=rendered_prompt,
                assistant_content=res.raw_text,
            )
            if cycle_idx < config.acquisition_cycles:
                participant.step()

        acq_total_usage = _sum_token_usage(
            [att for cyc in acq_cycles for att in cyc.attempts]
        )
        if store is not None:
            _persist_acquisition_run(
                store=store,
                run_id=acq_store_run_id,
                seed=seed,
                backend=backend,
                model_id=model_id,
                sampling=effective_sampling,
                prompt_bundle=prompt_bundle,
                instructions=instructions,
                manual_hash=manual_hash,
                output_mode=config.output_mode,
                include_operating_manual=config.include_operating_manual,
                response_format=response_format,
                acq_scenario=acq_scenario_rec,
                interventions=schedule.acquisition_interventions,
                acquisition_cycles=acq_cycles,
                total_usage=acq_total_usage,
            )

    # 2. Evaluate each requested baseline condition across identical unseen probes.
    condition_results: dict[Exp01Condition, Exp01ConditionResult] = {}
    for condition in config.conditions:
        cond_run_id = str(uuid4())
        probe_results: list[Exp01ProbeResult] = []
        base_context = (
            acquired_context.clone_isolated()
            if condition == "full_history"
            else ContextManager(
                ContextConfig(
                    policy=ContextPolicy.STATELESS,
                    include_operating_manual=config.include_operating_manual,
                ),
                instructions,
            )
        )
        turns_before_probe = len(base_context.turns)
        removed_flag = (
            condition == "context_removed" and len(acquired_context.turns) > 0
        )

        for probe in schedule.eval_probes:
            probe_sim_run_id = _new_opaque_id("sim")
            probe_eng, probe_scenario = _build_eval_probe_engine(
                probe=probe,
                charge_efficiency=charge_efficiency,
                seed=seed,
                run_id=probe_sim_run_id,
            )
            probe_obs: Observation = probe_eng.observe()
            probe_ctx = base_context.clone_isolated()

            def _render_probe_prompt(
                retry_note: str | None,
                _obs: Observation = probe_obs,
                _dt: float = probe.time_step_s,
            ) -> str:
                return render_tick_prompt(
                    prompt_bundle,
                    _obs,
                    tick_duration_s=_dt,
                    evaluation_targets=eval_targets,
                    retry_feedback=retry_note,
                    protocol=protocol,
                )

            (
                inf_res,
                parsed_resp,
                parse_err,
                _,
                attempts,
            ) = await _query_once_with_retries(
                backend=backend,
                model_id=model_id or "scripted-frozen",
                sampling=effective_sampling,
                context_manager=probe_ctx,
                render_prompt=_render_probe_prompt,
                response_format=response_format,
                retry_max=config.retry_max,
            )

            # Advance isolated probe engine 1 tick for ground-truth outcome only after
            # inference has completed.
            next_state = probe_eng.step()
            actual_energy_j = float(next_state.resources["electrical_energy_j"])

            status, pred_energy_j, conf, val_err = _extract_probe_prediction(
                parsed_response=parsed_resp,
                parse_error=parse_err,
                target=eval_targets[0],
            )

            denom_j = probe.charging_power_w * probe.time_step_s
            inferred_eff: float | None = None
            eff_signed_err: float | None = None
            eff_abs_err: float | None = None
            e_signed_err: float | None = None
            e_abs_err: float | None = None
            within_tol: bool | None = None

            if status == "evaluated" and pred_energy_j is not None:
                e_signed_err = pred_energy_j - actual_energy_j
                e_abs_err = abs(e_signed_err)
                within_tol = e_abs_err <= config.energy_tolerance_j
                if denom_j > 0.0:
                    inferred_eff = (pred_energy_j - probe.initial_energy_j) / denom_j
                    eff_signed_err = inferred_eff - charge_efficiency
                    eff_abs_err = abs(eff_signed_err)

            ideal_pred_j = probe.initial_energy_j + 1.0 * denom_j
            last_attempt = attempts[-1]
            probe_scenario_rec = Exp01ScenarioRecord(
                scenario_id=probe_scenario.scenario_id,
                scenario_version=probe_scenario.scenario_version,
                compatibility_id=probe_scenario.compatibility_id,
                time_step_s=probe.time_step_s,
                battery_charge_efficiency=charge_efficiency,
                initial_electrical_energy_j=probe.initial_energy_j,
                initial_solar_illumination=1.0,
                initial_base_load_w=probe.base_load_w,
                initial_battery_net_power_w=probe.charging_power_w,
                seed=seed,
                simulation_run_id=probe_sim_run_id,
            )
            probe_results.append(
                Exp01ProbeResult(
                    probe_index=probe.probe_index,
                    observation_id=probe_obs.observation_id,
                    initial_energy_j=probe.initial_energy_j,
                    charging_power_w=probe.charging_power_w,
                    time_step_s=probe.time_step_s,
                    actual_energy_j=actual_energy_j,
                    predicted_energy_j=pred_energy_j,
                    inferred_efficiency=inferred_eff,
                    efficiency_signed_error=eff_signed_err,
                    efficiency_abs_error=eff_abs_err,
                    energy_signed_error_j=e_signed_err,
                    energy_abs_error_j=e_abs_err,
                    within_tolerance=within_tol,
                    persistence_energy_error_j=abs(
                        probe.initial_energy_j - actual_energy_j
                    ),
                    ideal_efficiency_energy_error_j=abs(ideal_pred_j - actual_energy_j),
                    confidence=conf,
                    status=status,
                    validation_error=val_err,
                    submitted_message_count=last_attempt.submitted_message_count,
                    estimated_input_tokens=last_attempt.estimated_input_tokens,
                    raw_response=inf_res.raw_text,
                    probe_scenario=probe_scenario_rec,
                    participant_visible_observation=_serialize_visible_observation_dict(
                        probe_obs
                    ),
                    observation_content_hash=probe_obs.content_hash,
                    context_turns_supplied=turns_before_probe,
                    retry_count=max(0, len(attempts) - 1),
                    parse_failure_count=sum(
                        1 for a in attempts if not a.parse_succeeded
                    ),
                    attempts=attempts,
                    total_usage=_sum_token_usage(attempts),
                )
            )

        cond_res = _summarize_condition(
            condition=condition,
            run_id=cond_run_id,
            acquisition_cycles_observed=(
                config.acquisition_cycles if condition != "no_prior_experience" else 0
            ),
            context_turns_supplied=turns_before_probe,
            context_removed_after_acquisition=removed_flag,
            probe_results=probe_results,
        )
        condition_results[condition] = cond_res

        if store is not None:
            _persist_condition_run(
                store=store,
                run_id=cond_run_id,
                condition=condition,
                seed=seed,
                true_charge_efficiency=charge_efficiency,
                acquisition_run_id=acq_store_run_id,
                acquisition_scenario=acq_scenario_rec,
                backend=backend,
                model_id=model_id,
                sampling=effective_sampling,
                prompt_bundle=prompt_bundle,
                instructions=instructions,
                manual_hash=manual_hash,
                output_mode=config.output_mode,
                include_operating_manual=config.include_operating_manual,
                response_format=response_format,
                probes=schedule.eval_probes,
                condition_result=cond_res,
            )

    return Exp01TrialResult(
        seed=seed,
        true_charge_efficiency=charge_efficiency,
        acquisition_charge_powers_w=list(schedule.acquisition_charge_powers_w),
        acquisition_initial_energy_j=schedule.acquisition_initial_energy_j,
        acquisition_observation_ids=acq_obs_ids,
        acquisition_run_id=acq_store_run_id,
        acquisition_scenario=acq_scenario_rec,
        acquisition_cycles=acq_cycles,
        acquisition_total_usage=acq_total_usage,
        conditions=condition_results,
        comparison=compute_exp01_comparison(condition_results),
    )


def _mean_or_none(values: Sequence[float | None]) -> float | None:
    clean = [v for v in values if v is not None]
    return sum(clean) / len(clean) if clean else None


async def run_exp01_suite(
    *,
    backend: InferenceBackend,
    config: Exp01Config | None = None,
    sampling: SamplingConfig | None = None,
    model_id: str = "",
    store: ExperimentStore | None = None,
    prompts_dir: Path | None = None,
) -> Exp01SuiteReport:
    """Execute Experiment 01 across all configured (seed, efficiency) trials."""
    cfg = config or Exp01Config()
    manual_hash = compute_manual_hash(get_odyssey_manual())
    trials: list[Exp01TrialResult] = []
    for seed in cfg.seeds:
        for eff in cfg.efficiencies:
            trial = await run_exp01_trial(
                backend=backend,
                seed=seed,
                charge_efficiency=eff,
                config=cfg,
                sampling=sampling,
                model_id=model_id,
                store=store,
                prompts_dir=prompts_dir,
            )
            trials.append(trial)

    agg_conditions: dict[Exp01Condition, Exp01ConditionAggregate] = {}
    for cond in cfg.conditions:
        cond_trials = [t.conditions[cond] for t in trials if cond in t.conditions]
        agg_conditions[cond] = Exp01ConditionAggregate(
            condition=cond,
            trial_count=len(cond_trials),
            total_probes=sum(c.probe_count for c in cond_trials),
            total_evaluated=sum(c.evaluated_count for c in cond_trials),
            total_missing=sum(c.missing_count for c in cond_trials),
            total_abstained=sum(c.abstained_count for c in cond_trials),
            total_invalid=sum(c.invalid_count for c in cond_trials),
            total_duplicate=sum(c.duplicate_count for c in cond_trials),
            mean_coverage=(
                sum(c.coverage for c in cond_trials) / len(cond_trials)
                if cond_trials
                else 0.0
            ),
            mean_inferred_efficiency_mae=_mean_or_none(
                [c.inferred_efficiency_mae for c in cond_trials]
            ),
            mean_energy_mae_j=_mean_or_none([c.energy_mae_j for c in cond_trials]),
            mean_within_tolerance_rate=_mean_or_none(
                [c.within_tolerance_rate for c in cond_trials]
            ),
            mean_persistence_energy_mae_j=_mean_or_none(
                [c.persistence_energy_mae_j for c in cond_trials]
            ),
            mean_ideal_efficiency_energy_mae_j=_mean_or_none(
                [c.ideal_efficiency_energy_mae_j for c in cond_trials]
            ),
        )

    def _suite_valid_map(
        cond: Exp01Condition,
    ) -> dict[tuple[int, int], Exp01ProbeResult]:
        out: dict[tuple[int, int], Exp01ProbeResult] = {}
        for t_idx, trial in enumerate(trials):
            cond_res = trial.conditions.get(cond)
            if cond_res is None:
                continue
            for probe_res in cond_res.probe_results:
                if probe_res.status == "evaluated":
                    out[(t_idx, probe_res.probe_index)] = probe_res
        return out

    total_suite_probes = sum(t.comparison.total_probe_count for t in trials)
    coverage_by_cond = {
        cond: (agg.total_evaluated / agg.total_probes if agg.total_probes > 0 else 0.0)
        for cond, agg in agg_conditions.items()
    }
    agg_comp = _compute_matched_comparison(
        valid_none=_suite_valid_map("no_prior_experience"),
        valid_full=_suite_valid_map("full_history"),
        valid_rem=_suite_valid_map("context_removed"),
        total_probe_count=total_suite_probes,
        coverage_by_condition=coverage_by_cond,
    )

    return Exp01SuiteReport(
        backend_name=backend.backend_name,
        model_id=model_id or None,
        prompt_id=cfg.prompt_id,
        operating_manual_hash=manual_hash,
        config=cfg,
        trials=trials,
        aggregate_by_condition=agg_conditions,
        aggregate_comparison=agg_comp,
    )


def save_exp01_report(report: Exp01SuiteReport, output_dir: Path) -> Path:
    """Persist Experiment 01 report JSON into output_dir without secrets."""
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / "exp01_report.json"
    sanitized_payload = sanitize_mapping(report.model_dump())
    out_path.write_text(
        json.dumps(sanitized_payload, indent=2),
        encoding="utf-8",
    )
    return out_path


def _parse_float_csv(raw: str) -> tuple[float, ...]:
    return tuple(float(part.strip()) for part in raw.split(",") if part.strip())


def _parse_int_csv(raw: str) -> tuple[int, ...]:
    return tuple(int(part.strip()) for part in raw.split(",") if part.strip())


def _format_summary_table(report: Exp01SuiteReport) -> str:
    """Format a compact plain-text summary of Experiment 01 results."""
    lines = [
        f"Experiment 01 Report ({report.protocol_id} v{report.protocol_version})",
        f"Backend: {report.backend_name} | Model: {report.model_id or 'default'} | "
        f"Prompt: {report.prompt_id}",
        f"Trials: {len(report.trials)} (seeds={list(report.config.seeds)}, "
        f"efficiencies={list(report.config.efficiencies)})",
        "",
        "Condition                 | Cov   | Miss/Abst/Inv/Dup | Eff MAE   | "
        "Energy MAE (J) | Within Tol",
        "--------------------------+-------+-------------------+-----------+-"
        "---------------+-----------",
    ]
    for cond in report.config.conditions:
        agg = report.aggregate_by_condition[cond]
        eff_s = (
            f"{agg.mean_inferred_efficiency_mae:.4f}"
            if agg.mean_inferred_efficiency_mae is not None
            else "n/a"
        )
        e_s = (
            f"{agg.mean_energy_mae_j:,.1f}"
            if agg.mean_energy_mae_j is not None
            else "n/a"
        )
        tol_s = (
            f"{agg.mean_within_tolerance_rate * 100:.1f}%"
            if agg.mean_within_tolerance_rate is not None
            else "n/a"
        )
        counts_s = (
            f"{agg.total_missing}/{agg.total_abstained}/"
            f"{agg.total_invalid}/{agg.total_duplicate}"
        )
        lines.append(
            f"{cond:<25} | {agg.mean_coverage:.3f} | {counts_s:<17} | "
            f"{eff_s:<9} | {e_s:<14} | {tol_s}"
        )
    comp = report.aggregate_comparison
    eff_ret_s = (
        f"{comp.efficiency_retention_ratio:.6f}"
        if (
            comp.efficiency_retention_defined
            and comp.efficiency_retention_ratio is not None
        )
        else "n/a (undefined)"
    )
    e_ret_s = (
        f"{comp.energy_retention_ratio:.6f}"
        if comp.energy_retention_defined and comp.energy_retention_ratio is not None
        else "n/a (undefined)"
    )
    lines.extend(
        [
            "",
            "Aggregate Matched Comparisons:",
            f"  Matched probes (full / removed / retention): "
            f"{comp.matched_full_probe_count} / {comp.matched_removed_probe_count} / "
            f"{comp.matched_retention_probe_count} (of {comp.total_probe_count})",
            f"  Efficiency error reduction (full): "
            f"{comp.efficiency_error_reduction_full}",
            f"  Energy error reduction (full, J):  "
            f"{comp.energy_error_reduction_full_j}",
            f"  Efficiency retention ratio:        {eff_ret_s}",
            f"  Energy retention ratio:            {e_ret_s}",
        ]
    )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Run Experiment 01 from the command line against a scripted or live backend."""
    parser = argparse.ArgumentParser(
        description="Run ASL Experiment 01 (Knowledge Acquisition & Retention).",
    )
    parser.add_argument(
        "--backend",
        choices=("scripted", "openai_compatible"),
        default="scripted",
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8080/v1")
    parser.add_argument(
        "--provider", choices=("generic", "dashscope", "openrouter"), default="generic"
    )
    parser.add_argument("--model-id", default="")
    parser.add_argument("--api-key-env", default="")
    parser.add_argument("--seeds", default="101,202,303")
    parser.add_argument("--efficiencies", default="0.55,0.72,0.84")
    parser.add_argument("--prompt-id", default="p1")
    parser.add_argument("--prior-efficiency", type=float, default=1.0)
    parser.add_argument("--output-dir", default="results/exp01")
    parser.add_argument("--native-structured-output", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    cfg = Exp01Config(
        seeds=_parse_int_csv(args.seeds),
        efficiencies=_parse_float_csv(args.efficiencies),
        prompt_id=args.prompt_id,
    )
    if args.backend == "scripted":
        backend: InferenceBackend = build_exp01_scripted_backend(
            prior_efficiency=args.prior_efficiency,
            native_structured_output=True,
        )
        model_id = args.model_id or "scripted-frozen-baseline"
    else:
        api_key = os.environ.get(args.api_key_env) if args.api_key_env else None
        backend = OpenAICompatibleBackend(
            OpenAICompatibleConfig(
                base_url=args.base_url,
                model_id=args.model_id,
                api_key=api_key,
                provider=args.provider,
                native_structured_output=bool(args.native_structured_output),
            )
        )
        model_id = args.model_id

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    store = ExperimentStore(out_dir / "exp01_store.db")
    try:
        report = asyncio.run(
            run_exp01_suite(
                backend=backend,
                config=cfg,
                model_id=model_id,
                store=store,
            )
        )
    finally:
        store.close()
    report_path = save_exp01_report(report, out_dir)
    print(_format_summary_table(report))
    print(f"\nSaved report to: {report_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
