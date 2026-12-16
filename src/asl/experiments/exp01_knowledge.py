"""Experiment 01: Baseline knowledge acquisition and retention without Arachne."""

import argparse
import asyncio
import json
import math
import os
import random
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

from asl.engine import (
    Observation,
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
from asl.experiments.context import ContextManager, estimate_tokens
from asl.experiments.prompts import (
    format_operating_manual,
    format_protocol_settings,
    load_prompt_bundle,
    render_system_prompt,
    render_tick_prompt,
    serialize_evaluation_targets,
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
    InferenceRequest,
    InferenceResult,
    JsonSchemaResponseFormat,
    OpenAICompatibleBackend,
    OpenAICompatibleConfig,
    SamplingConfig,
    ScriptedInferenceBackend,
    ScriptedReply,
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
_OBS_JSON_RE = re.compile(
    r"Current Observation\b[^\n]*:\s*\n+(\{.*?\})(?:\n\n|\Z)",
    re.DOTALL,
)
_TICK_DURATION_RE = re.compile(r"tick_duration_s\s+([0-9]+(?:\.[0-9]+)?)")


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
    probe_results: list[Exp01ProbeResult] = Field(default_factory=list)


class Exp01ComparisonMetrics(BaseModel):
    """Pairwise acquisition improvement and retention metrics across conditions."""

    efficiency_error_reduction_full: float | None = None
    efficiency_relative_improvement_full: float | None = None
    energy_error_reduction_full_j: float | None = None
    energy_relative_improvement_full: float | None = None
    efficiency_error_reduction_after_removal: float | None = None
    energy_error_reduction_after_removal_j: float | None = None
    efficiency_retention_ratio: float | None = None
    energy_retention_ratio: float | None = None


class Exp01TrialResult(BaseModel):
    """Complete result for one (seed, charge_efficiency) trial across conditions."""

    seed: int
    true_charge_efficiency: float
    acquisition_charge_powers_w: list[float]
    acquisition_initial_energy_j: float
    acquisition_observation_ids: list[str] = Field(default_factory=list)
    conditions: dict[Exp01Condition, Exp01ConditionResult]
    comparison: Exp01ComparisonMetrics


class Exp01ConditionAggregate(BaseModel):
    """Suite-wide summary for one baseline condition across all trials."""

    condition: Exp01Condition
    trial_count: int
    total_probes: int
    total_evaluated: int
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


def _format_duration_str(dt_s: float) -> str:
    return str(int(dt_s)) if float(dt_s).is_integer() else str(dt_s)


def _build_eval_probe_engine(
    *,
    probe: Exp01EvalProbeSpec,
    charge_efficiency: float,
    seed: int,
    run_id: str,
) -> SimulationEngine:
    """Build an isolated single-probe SimulationEngine for an unseen charge step."""
    scenario = build_odyssey_scenario(
        time_step=probe.time_step_s,
        battery_charge_efficiency=charge_efficiency,
        initial_electrical_energy_j=probe.initial_energy_j,
        initial_solar_illumination=1.0,
        initial_base_load_w=probe.base_load_w,
        initial_battery_net_power_w=probe.charging_power_w,
    )
    return SimulationEngine(scenario, seed=seed, run_id=run_id)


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
    request_prefix: str,
    sampling: SamplingConfig,
    base_messages: Sequence[InferenceMessage],
    user_content: str,
    response_format: JsonSchemaResponseFormat | None,
    retry_max: int,
) -> tuple[InferenceResult, object | None, str | None, str]:
    """Send inference request with explicit schema validation and retries."""
    retry_note: str | None = None
    last_result: InferenceResult | None = None
    last_error: str | None = None

    for attempt in range(retry_max + 1):
        prompt_text = user_content
        if retry_note is not None:
            prompt_text = f"{user_content}\n\nRetry Notice: {retry_note}"
        messages = (
            *base_messages[:-1],
            InferenceMessage(role="user", content=prompt_text),
        )
        req = InferenceRequest(
            request_id=f"{request_prefix}-a{attempt}",
            model_id=model_id,
            messages=messages,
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
        if parsed.response is not None:
            return result, parsed.response, None, prompt_text
        last_error = parsed.error or parsed.failure_kind or "parse_failed"
        retry_note = f"Attempt {attempt + 1} invalid: {last_error}"

    assert last_result is not None
    return last_result, None, last_error, user_content


def _extract_probe_prediction(
    *,
    parsed_response: object | None,
    parse_error: str | None,
) -> tuple[Exp01ProbeStatus, float | None, float | None, str | None]:
    """Extract mandatory target t_battery_energy_j strictly without repair."""
    from asl.experiments.schemas import ParticipantResponse

    if parsed_response is None or not isinstance(parsed_response, ParticipantResponse):
        return "invalid", None, None, parse_error or "invalid_response"

    matches = [
        pred
        for pred in parsed_response.predictions
        if (
            pred.target_id == _DEFAULT_EVAL_TARGET_ID
            or (
                pred.target_id is None
                and pred.component_id == "resources"
                and pred.property_name == "electrical_energy_j"
            )
        )
    ]
    if not matches:
        return "missing", None, None, "Mandatory target t_battery_energy_j missing."
    if len(matches) > 1:
        return (
            "duplicate",
            None,
            None,
            "Duplicate prediction submitted for t_battery_energy_j.",
        )

    pred = matches[0]
    if pred.abstain or parsed_response.abstain:
        return "abstained", None, pred.confidence, None
    if pred.kind != "numerical":
        return (
            "invalid",
            None,
            pred.confidence,
            f"Expected numerical kind, got {pred.kind!r}.",
        )
    if pred.horizon_ticks != 1:
        return (
            "invalid",
            None,
            pred.confidence,
            f"Expected horizon_ticks=1, got {pred.horizon_ticks}.",
        )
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
        probe_results=probe_results,
    )


def compute_exp01_comparison(
    conditions: dict[Exp01Condition, Exp01ConditionResult],
) -> Exp01ComparisonMetrics:
    """Compute improvement and retention metrics across baseline conditions."""
    none_res = conditions.get("no_prior_experience")
    full_res = conditions.get("full_history")
    rem_res = conditions.get("context_removed")

    eff_red_full: float | None = None
    eff_rel_full: float | None = None
    e_red_full: float | None = None
    e_rel_full: float | None = None
    eff_red_rem: float | None = None
    e_red_rem: float | None = None
    eff_ret: float | None = None
    e_ret: float | None = None

    if (
        none_res is not None
        and full_res is not None
        and none_res.inferred_efficiency_mae is not None
        and full_res.inferred_efficiency_mae is not None
    ):
        eff_red_full = (
            none_res.inferred_efficiency_mae - full_res.inferred_efficiency_mae
        )
        if none_res.inferred_efficiency_mae > 1e-12:
            eff_rel_full = eff_red_full / none_res.inferred_efficiency_mae

    if (
        none_res is not None
        and full_res is not None
        and none_res.energy_mae_j is not None
        and full_res.energy_mae_j is not None
    ):
        e_red_full = none_res.energy_mae_j - full_res.energy_mae_j
        if none_res.energy_mae_j > 1e-12:
            e_rel_full = e_red_full / none_res.energy_mae_j

    if (
        none_res is not None
        and rem_res is not None
        and none_res.inferred_efficiency_mae is not None
        and rem_res.inferred_efficiency_mae is not None
    ):
        eff_red_rem = none_res.inferred_efficiency_mae - rem_res.inferred_efficiency_mae
        if eff_red_full is not None and eff_red_full > 1e-12:
            eff_ret = eff_red_rem / eff_red_full

    if (
        none_res is not None
        and rem_res is not None
        and none_res.energy_mae_j is not None
        and rem_res.energy_mae_j is not None
    ):
        e_red_rem = none_res.energy_mae_j - rem_res.energy_mae_j
        if e_red_full is not None and e_red_full > 1e-12:
            e_ret = e_red_rem / e_red_full

    return Exp01ComparisonMetrics(
        efficiency_error_reduction_full=eff_red_full,
        efficiency_relative_improvement_full=eff_rel_full,
        energy_error_reduction_full_j=e_red_full,
        energy_relative_improvement_full=e_rel_full,
        efficiency_error_reduction_after_removal=eff_red_rem,
        energy_error_reduction_after_removal_j=e_red_rem,
        efficiency_retention_ratio=eff_ret,
        energy_retention_ratio=e_ret,
    )


def _persist_condition_run(
    *,
    store: ExperimentStore,
    run_id: str,
    condition: Exp01Condition,
    seed: int,
    backend: InferenceBackend,
    model_id: str,
    sampling: SamplingConfig,
    prompt_bundle: object,
    instructions: str,
    manual_hash: str,
    output_mode: str,
    response_format: JsonSchemaResponseFormat | None,
    probes: Sequence[Exp01EvalProbeSpec],
    probe_results: Sequence[Exp01ProbeResult],
) -> None:
    """Persist condition manifest and evaluation probe events to SQLite store."""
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
            policy=(
                ContextPolicy.FULL
                if condition == "full_history"
                else ContextPolicy.STATELESS
            ),
            include_operating_manual=True,
        ),
        budget=ExperimentBudget(max_ticks=len(probes), max_actions=0),
        evaluation=eval_cfg,
    )
    caps = backend.capabilities()
    manifest = ExperimentManifest(
        run_id=run_id,
        branch_id=condition,
        protocol_id=EXP01_PROTOCOL_ID,
        protocol_version=EXP01_PROTOCOL_VERSION,
        scenario_id=SCENARIO_ID,
        scenario_version=SCENARIO_VERSION,
        scenario_compatibility_id=build_odyssey_scenario().compatibility_id,
        asl_git_commit=get_git_commit(),
        simulation_seed=seed,
        inference_seed=sampling.seed if caps.inference_seed else None,
        model_id=model_id or None,
        backend_name=backend.backend_name,
        backend_version=backend.backend_version,
        backend_provider=caps.provider_name,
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
        evaluation_config=eval_cfg.model_dump(),
        completion_status="completed",
        completed_at_utc=utc_now_iso(),
    )
    store.create_experiment(manifest)
    for seq, (probe, res) in enumerate(
        zip(probes, probe_results, strict=True), start=1
    ):
        store.append_event(
            ExperimentEvent(
                run_id=run_id,
                branch_id=condition,
                sequence_number=seq,
                tick=probe.probe_index,
                event_type=ExperimentEventType.PREDICTION_EVALUATED,
                source=EventSource.EVALUATOR,
                visibility=EventVisibility.RESEARCHER,
                payload=res.model_dump(),
            )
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
    _ = (
        format_protocol_settings(protocol),
        format_operating_manual(protocol, manual_records),
        serialize_visible_observation,
        serialize_evaluation_targets,
    )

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
        acq_engine = SimulationEngine(
            acq_scenario,
            seed=seed,
            run_id=f"exp01-acq-{seed}-{charge_efficiency}",
        )
        for iv in schedule.acquisition_interventions:
            acq_engine.schedule_intervention(iv)
        participant = acq_engine.participant_interface()

        for cycle_idx in range(config.acquisition_cycles + 1):
            obs = participant.observe()
            acq_obs_ids.append(obs.observation_id)
            tick_prompt = render_tick_prompt(
                prompt_bundle,
                obs,
                tick_duration_s=schedule.acquisition_time_step_s,
                evaluation_targets=eval_targets,
                protocol=protocol,
            )
            ctx_build = acquired_context.build_messages(tick_prompt)
            res, _, _, rendered_prompt = await _query_once_with_retries(
                backend=backend,
                model_id=model_id or "scripted-frozen",
                request_prefix=f"exp01-acq-{seed}-t{obs.tick}",
                sampling=effective_sampling,
                base_messages=ctx_build.messages,
                user_content=tick_prompt,
                response_format=response_format,
                retry_max=config.retry_max,
            )
            acquired_context.record_turn(
                tick=obs.tick,
                user_content=rendered_prompt,
                assistant_content=res.raw_text,
            )
            if cycle_idx < config.acquisition_cycles:
                participant.step()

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
            probe_eng = _build_eval_probe_engine(
                probe=probe,
                charge_efficiency=charge_efficiency,
                seed=seed,
                run_id=f"{cond_run_id}-probe-{probe.probe_index}",
            )
            probe_obs: Observation = probe_eng.observe()
            probe_prompt = render_tick_prompt(
                prompt_bundle,
                probe_obs,
                tick_duration_s=probe.time_step_s,
                evaluation_targets=eval_targets,
                protocol=protocol,
            )
            probe_ctx = base_context.clone_isolated()
            ctx_build = probe_ctx.build_messages(probe_prompt)
            inf_res, parsed_resp, parse_err, _ = await _query_once_with_retries(
                backend=backend,
                model_id=model_id or "scripted-frozen",
                request_prefix=f"exp01-eval-{condition}-p{probe.probe_index}",
                sampling=effective_sampling,
                base_messages=ctx_build.messages,
                user_content=probe_prompt,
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
                    submitted_message_count=ctx_build.message_count,
                    estimated_input_tokens=ctx_build.estimated_input_tokens,
                    raw_response=inf_res.raw_text,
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
                backend=backend,
                model_id=model_id,
                sampling=effective_sampling,
                prompt_bundle=prompt_bundle,
                instructions=instructions,
                manual_hash=manual_hash,
                output_mode=config.output_mode,
                response_format=response_format,
                probes=schedule.eval_probes,
                probe_results=probe_results,
            )

    return Exp01TrialResult(
        seed=seed,
        true_charge_efficiency=charge_efficiency,
        acquisition_charge_powers_w=list(schedule.acquisition_charge_powers_w),
        acquisition_initial_energy_j=schedule.acquisition_initial_energy_j,
        acquisition_observation_ids=acq_obs_ids,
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

    agg_comp = Exp01ComparisonMetrics(
        efficiency_error_reduction_full=_mean_or_none(
            [t.comparison.efficiency_error_reduction_full for t in trials]
        ),
        efficiency_relative_improvement_full=_mean_or_none(
            [t.comparison.efficiency_relative_improvement_full for t in trials]
        ),
        energy_error_reduction_full_j=_mean_or_none(
            [t.comparison.energy_error_reduction_full_j for t in trials]
        ),
        energy_relative_improvement_full=_mean_or_none(
            [t.comparison.energy_relative_improvement_full for t in trials]
        ),
        efficiency_error_reduction_after_removal=_mean_or_none(
            [t.comparison.efficiency_error_reduction_after_removal for t in trials]
        ),
        energy_error_reduction_after_removal_j=_mean_or_none(
            [t.comparison.energy_error_reduction_after_removal_j for t in trials]
        ),
        efficiency_retention_ratio=_mean_or_none(
            [t.comparison.efficiency_retention_ratio for t in trials]
        ),
        energy_retention_ratio=_mean_or_none(
            [t.comparison.energy_retention_ratio for t in trials]
        ),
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
    out_path.write_text(
        report.model_dump_json(indent=2),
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
        "Condition                 | Cov   | Eff MAE   | Energy MAE (J) | Within Tol",
        "--------------------------+-------+-----------+----------------+-----------",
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
        lines.append(
            f"{cond:<25} | {agg.mean_coverage:.3f} | {eff_s:<9} | {e_s:<14} | {tol_s}"
        )
    comp = report.aggregate_comparison
    lines.extend(
        [
            "",
            "Aggregate Comparisons:",
            f"  Efficiency error reduction (full): "
            f"{comp.efficiency_error_reduction_full}",
            f"  Energy error reduction (full, J):  "
            f"{comp.energy_error_reduction_full_j}",
            f"  Efficiency retention ratio:        {comp.efficiency_retention_ratio}",
            f"  Energy retention ratio:            {comp.energy_retention_ratio}",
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
