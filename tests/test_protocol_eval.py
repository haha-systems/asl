"""Tests for mandatory predictions, baselines, feedback, context integrity, and v2."""

import json
import math
from pathlib import Path

import pytest

from asl.engine import ComponentObservation, Observation
from asl.events import ExperimentEventType, ExperimentManifest, ExperimentStore
from asl.experiments import (
    BaselinePredictor,
    ContextConfig,
    ContextIntegrityMonitor,
    ContextManager,
    ContextPolicy,
    EvaluationConfig,
    EvaluationTarget,
    ExperimentBudget,
    ExperimentProtocolConfig,
    ExperimentRunner,
    ExperimentStatus,
    PredictionFeedbackPolicy,
    PredictionSpec,
    PredictionTracker,
    RetryPolicy,
    build_participant_system_instructions,
    build_scripted_participant_backend,
    format_observation_prompt,
    get_reference_experiment,
)
from asl.inference import InferenceMessage, ScriptedInferenceBackend, ScriptedReply
from asl.scenarios.human import build_odyssey_scenario, get_odyssey_manual


def _make_obs(tick: int, temp_k: float, soc: float = 0.85) -> Observation:
    """Create a deterministic Observation for causal baseline and metric tests."""
    return Observation(
        tick=tick,
        elapsed_time=float(tick * 60),
        observation_id=f"obs-{tick}",
        resources={"electrical_energy_j": soc * 20_000_000.0},
        components={
            "habitat": ComponentObservation(
                component_id="habitat",
                component_type="habitat_module",
                operating_state="nominal",
                properties={"temperature_k": temp_k},
                supported_actions=(),
            ),
            "battery_bank": ComponentObservation(
                component_id="battery_bank",
                component_type="battery",
                operating_state="online",
                properties={"soc": soc},
                supported_actions=(),
            ),
        },
    )


def _reply_with_predictions(
    predictions: list[dict[str, object]],
    *,
    action: dict[str, object] | None = None,
    input_tokens: int | None = 120,
    output_tokens: int | None = 40,
    cached_input_tokens: int | None = None,
    prompt_truncated: bool = False,
) -> ScriptedReply:
    """Build a ScriptedReply containing predictions and optional action/usage."""
    payload = {
        "observations_acknowledged": ["ok"],
        "hypotheses": ["Nominal"],
        "reported_rationale": "Automated protocol test reply.",
        "predictions": predictions,
        "uncertainty": 0.1,
        "requested_action": action,
        "belief_revisions": [],
        "abstain": action is None,
    }
    return ScriptedReply(
        text=json.dumps(payload),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_input_tokens=cached_input_tokens,
        prompt_truncated=prompt_truncated,
    )


def test_mandatory_validation_missing_duplicate_invalid_and_abstain() -> None:
    """Verify explicit status tracking for missing, duplicate, invalid, and abstain."""
    targets = (
        EvaluationTarget(
            target_id="t_temp",
            component_id="habitat",
            property_name="temperature_k",
            unit="K",
            kind="numerical",
            horizon_ticks=1,
            tolerance=0.2,
            mandatory=True,
        ),
        EvaluationTarget(
            target_id="t_soc",
            component_id="battery_bank",
            property_name="soc",
            unit="fraction",
            kind="numerical",
            horizon_ticks=1,
            tolerance=0.01,
            mandatory=True,
        ),
    )
    baselines = BaselinePredictor()
    tracker = PredictionTracker()
    obs0 = _make_obs(0, 295.0, 0.85)
    baselines.record_observation(obs0)

    # Tick 0: valid t_temp, explicit abstention on t_soc, plus unknown target_id.
    recs0, _ = tracker.record_turn_predictions(
        observation=obs0,
        submitted_specs=(
            PredictionSpec(
                component_id="habitat",
                property_name="temperature_k",
                kind="numerical",
                expected_value=295.1,
                horizon_ticks=1,
                target_id="t_temp",
                confidence=0.9,
            ),
            PredictionSpec(
                component_id="battery_bank",
                property_name="soc",
                kind="numerical",
                expected_value=None,
                abstain=True,
                horizon_ticks=1,
                target_id="t_soc",
            ),
            PredictionSpec(
                component_id="habitat",
                property_name="temperature_k",
                kind="numerical",
                expected_value=300.0,
                horizon_ticks=1,
                target_id="unknown_target",
            ),
        ),
        targets=targets,
        action_summary="none",
        max_ticks=5,
        baseline_predictor=baselines,
    )
    statuses0 = {r.spec.target_id: r.status for r in recs0}
    assert statuses0["t_temp"] == "pending"
    assert statuses0["t_soc"] == "abstained"
    assert statuses0["unknown_target"] == "invalid"

    # Tick 1: duplicate on t_temp, missing on t_soc.
    obs1 = _make_obs(1, 295.1, 0.84)
    tracker.evaluate_due(obs1)
    tracker.evaluate_due_baselines(obs1)
    baselines.record_observation(obs1)
    recs1, _ = tracker.record_turn_predictions(
        observation=obs1,
        submitted_specs=(
            PredictionSpec(
                component_id="habitat",
                property_name="temperature_k",
                kind="numerical",
                expected_value=295.2,
                horizon_ticks=1,
                target_id="t_temp",
            ),
            PredictionSpec(
                component_id="habitat",
                property_name="temperature_k",
                kind="numerical",
                expected_value=295.9,
                horizon_ticks=1,
                target_id="t_temp",
            ),
        ),
        targets=targets,
        action_summary="none",
        max_ticks=5,
        baseline_predictor=baselines,
    )
    assert [r.status for r in recs1 if r.spec.target_id == "t_temp"] == [
        "duplicate",
        "duplicate",
    ]
    assert [r.status for r in recs1 if r.spec.target_id == "t_soc"] == ["missing"]

    summary = tracker.summary()
    assert summary["missing"] == 1
    assert summary["abstained"] == 1
    assert summary["invalid"] == 1
    assert summary["duplicate"] == 2
    assert summary["mae_suppressed_mixed_units"] is False
    assert summary["coverage"] == pytest.approx(1 / 5)


def test_baselines_are_causal_and_metrics_prevent_mixed_unit_aggregation() -> None:
    """Verify baseline causality, linear unavailability, and per-quantity metrics."""
    target_temp = EvaluationTarget(
        target_id="t_temp",
        component_id="habitat",
        property_name="temperature_k",
        unit="K",
        kind="numerical",
        horizon_ticks=1,
        tolerance=0.5,
        mandatory=True,
    )
    target_soc = EvaluationTarget(
        target_id="t_soc",
        component_id="battery_bank",
        property_name="soc",
        unit="fraction",
        kind="numerical",
        horizon_ticks=1,
        tolerance=0.05,
        mandatory=True,
    )

    # Inject a decoy future observation at tick 5 into predictor history to prove
    # predictions at tick 0 and tick 1 ignore future ticks.
    predictor = BaselinePredictor()
    obs0 = _make_obs(0, 290.0, 0.80)
    obs1 = _make_obs(1, 292.0, 0.78)
    obs2 = _make_obs(2, 294.0, 0.76)
    future_decoy = _make_obs(5, 999.0, 0.01)

    predictor.record_observation(obs0)
    predictor.record_observation(future_decoy)

    p0_pers, p0_lin = predictor.generate_for_target(target_temp, obs0)
    assert p0_pers.expected_value == pytest.approx(290.0)
    assert p0_lin.status == "unavailable"

    predictor.record_observation(obs1)
    p1_pers, p1_lin = predictor.generate_for_target(target_temp, obs1)
    assert p1_pers.expected_value == pytest.approx(292.0)
    # Rate between tick 0 (290.0) and tick 1 (292.0) is +2.0 K/tick -> 294.0 K.
    assert p1_lin.status == "pending"
    assert p1_lin.expected_value == pytest.approx(294.0)

    # Score matched model predictions across two incompatible physical units.
    clean_pred = BaselinePredictor()
    tracker = PredictionTracker()
    clean_pred.record_observation(obs0)
    tracker.record_turn_predictions(
        observation=obs0,
        submitted_specs=(
            PredictionSpec(
                component_id="habitat",
                property_name="temperature_k",
                kind="numerical",
                expected_value=290.0,
                horizon_ticks=1,
                target_id="t_temp",
            ),
            PredictionSpec(
                component_id="battery_bank",
                property_name="soc",
                kind="numerical",
                expected_value=0.78,
                horizon_ticks=1,
                target_id="t_soc",
            ),
        ),
        targets=(target_temp, target_soc),
        action_summary="none",
        max_ticks=4,
        baseline_predictor=clean_pred,
    )
    tracker.evaluate_due(obs1)
    tracker.evaluate_due_baselines(obs1)
    clean_pred.record_observation(obs1)

    tracker.record_turn_predictions(
        observation=obs1,
        submitted_specs=(
            PredictionSpec(
                component_id="habitat",
                property_name="temperature_k",
                kind="numerical",
                expected_value=293.0,
                horizon_ticks=1,
                target_id="t_temp",
            ),
            PredictionSpec(
                component_id="battery_bank",
                property_name="soc",
                kind="numerical",
                expected_value=0.76,
                horizon_ticks=1,
                target_id="t_soc",
            ),
        ),
        targets=(target_temp, target_soc),
        action_summary="none",
        max_ticks=4,
        baseline_predictor=clean_pred,
    )
    tracker.evaluate_due(obs2)
    tracker.evaluate_due_baselines(obs2)

    summary = tracker.summary(first_intervention_tick=1)
    assert summary["mae_suppressed_mixed_units"] is True
    assert summary["mean_absolute_error"] is None

    by_target = {g["target_id"]: g for g in summary["by_target"]}  # type: ignore[index]
    temp_grp = by_target["t_temp"]
    # Model temp errors: tick0->1: (290 - 292) = -2.0 (abs 2.0),
    # tick1->2: (293 - 294) = -1.0 (abs 1.0).
    # MAE = 1.5, RMSE = sqrt((4 + 1)/2) = sqrt(2.5), signed_error = -1.5.
    assert temp_grp["model"]["mae"] == pytest.approx(1.5)
    assert temp_grp["model"]["rmse"] == pytest.approx(math.sqrt(2.5))
    assert temp_grp["model"]["mean_signed_error"] == pytest.approx(-1.5)
    assert temp_grp["model"]["within_tolerance_rate"] == pytest.approx(0.0)
    assert temp_grp["model"]["exact_match_rate"] == pytest.approx(0.0)
    assert temp_grp["baselines"]["persistence"]["mae"] == pytest.approx(2.0)
    # Relative improvement vs persistence: (2.0 - 1.5) / 2.0 = +0.25.
    assert temp_grp["baselines"]["persistence"][
        "relative_mae_improvement"
    ] == pytest.approx(0.25)
    assert temp_grp["before_intervention"]["model"]["mae"] == pytest.approx(2.0)
    assert temp_grp["after_intervention"]["model"]["mae"] == pytest.approx(1.0)

    soc_grp = by_target["t_soc"]
    assert soc_grp["model"]["exact_match_rate"] == pytest.approx(1.0)
    assert soc_grp["model"]["within_tolerance_rate"] == pytest.approx(1.0)


async def test_prediction_feedback_isolation_and_prompt_invariance(
    tmp_path: Path,
) -> None:
    """Verify disabled feedback keeps prompts intact and resolved outcomes isolate."""
    scenario = build_odyssey_scenario()
    store = ExperimentStore(tmp_path / "feedback.db")
    target = EvaluationTarget(
        target_id="t_hab_temp",
        component_id="habitat",
        property_name="temperature_k",
        unit="K",
        kind="numerical",
        horizon_ticks=1,
        tolerance=0.05,
    )
    protocol_off = ExperimentProtocolConfig(
        context=ContextConfig(policy=ContextPolicy.STATELESS),
        prediction_feedback=PredictionFeedbackPolicy.DISABLED,
        budget=ExperimentBudget(max_ticks=2),
        evaluation=EvaluationConfig(targets=(target,)),
    )
    manual = get_odyssey_manual()
    sys_prompt = build_participant_system_instructions(protocol_off, manual)
    assert "Parameters" not in sys_prompt or "list of {name, value}" in sys_prompt

    obs0 = _make_obs(0, 295.0)
    base_prompt = format_observation_prompt(obs0, evaluation_targets=(target,))
    assert "Previous Resolved Predictions:" not in base_prompt

    replies_off = (
        _reply_with_predictions(
            [
                {
                    "component_id": "habitat",
                    "property_name": "temperature_k",
                    "kind": "numerical",
                    "expected_value": 295.4,
                    "horizon_ticks": 1,
                    "target_id": "t_hab_temp",
                }
            ]
        ),
        _reply_with_predictions(
            [
                {
                    "component_id": "habitat",
                    "property_name": "temperature_k",
                    "kind": "numerical",
                    "expected_value": 295.4,
                    "horizon_ticks": 1,
                    "target_id": "t_hab_temp",
                }
            ]
        ),
    )
    backend_off = ScriptedInferenceBackend(replies=replies_off)
    runner_off = ExperimentRunner(
        scenario=scenario,
        backend=backend_off,
        store=store,
        protocol=protocol_off,
        seed=1,
    )
    await runner_off.start()
    if runner_off._run_task is not None:
        await runner_off._run_task
    assert all(
        "Previous Resolved Predictions" not in req.messages[-1].content
        for req in backend_off.recorded_requests
    )

    # Enable resolved_outcomes feedback: tick 1 prompt gets participant-visible
    # predicted vs observed values only (no tolerance/error/baselines/ground truth).
    protocol_on = protocol_off.model_copy(
        update={"prediction_feedback": PredictionFeedbackPolicy.RESOLVED_OUTCOMES}
    )
    backend_on = ScriptedInferenceBackend(replies=replies_off)
    runner_on = ExperimentRunner(
        scenario=scenario,
        backend=backend_on,
        store=store,
        protocol=protocol_on,
        seed=1,
    )
    await runner_on.start()
    if runner_on._run_task is not None:
        await runner_on._run_task
    assert runner_on.manifest.prediction_feedback_policy == "resolved_outcomes"
    tick0_user = backend_on.recorded_requests[0].messages[-1].content
    tick1_user = backend_on.recorded_requests[1].messages[-1].content
    assert "Previous Resolved Predictions:" not in tick0_user
    assert "Previous Resolved Predictions:" in tick1_user
    for forbidden in (
        "tolerance",
        "within_tolerance",
        "signed_error",
        "persistence",
        "linear_extrapolation",
        "internal_state",
        "overtemp_limit_k",
    ):
        assert forbidden not in tick1_user
    store.close()


async def test_context_integrity_caching_suspected_confirmed_and_strict_halt(
    tmp_path: Path,
) -> None:
    """Verify prompt cache handling, truncation detection, and strict halting."""
    ctx = ContextManager(
        ContextConfig(policy=ContextPolicy.FULL, context_window_tokens=1000),
        "System prompt",
    )
    monitor = ContextIntegrityMonitor()

    # Turn 1: nominal usage matching estimation.
    b1 = ctx.build_messages("tick 0 observation " * 12)
    r1 = monitor.check_post_response(
        tick=0,
        request_id="req-0",
        policy=ContextPolicy.FULL,
        ctx_build=b1,
        configured_context_capacity_tokens=1000,
        reserved_output_tokens=128,
        backend_input_tokens=150,
        backend_cached_tokens=None,
        backend_reported_truncation=False,
    )
    assert r1.status == "ok"

    # Turn 2: prompt grows, uncached tokens drop because 160 tokens were cached -> OK!
    ctx.record_turn(
        tick=0,
        user_content="tick 0 observation " * 12,
        assistant_content='{"abstain": true}' * 6,
    )
    b2 = ctx.build_messages("tick 1 observation " * 15)
    r2_cached = monitor.check_post_response(
        tick=1,
        request_id="req-1",
        policy=ContextPolicy.FULL,
        ctx_build=b2,
        configured_context_capacity_tokens=1000,
        reserved_output_tokens=128,
        backend_input_tokens=80,
        backend_cached_tokens=160,
        backend_reported_truncation=False,
    )
    assert r2_cached.status == "ok"

    # Turn 3: uncached input tokens drop without cache while context grew -> suspected.
    ctx.record_turn(
        tick=1,
        user_content="tick 1 observation " * 15,
        assistant_content='{"abstain": true}' * 6,
    )
    b3 = ctx.build_messages("tick 2 observation " * 20)
    assert [m.role for m in b3.messages] == [
        "system",
        "user",
        "assistant",
        "user",
        "assistant",
        "user",
    ]
    assert b3.message_count == 6
    assert b3.estimated_input_tokens > 0
    r3_suspected = monitor.check_post_response(
        tick=2,
        request_id="req-2",
        policy=ContextPolicy.FULL,
        ctx_build=b3,
        configured_context_capacity_tokens=1000,
        reserved_output_tokens=128,
        backend_input_tokens=110,
        backend_cached_tokens=None,
        backend_reported_truncation=False,
    )
    assert r3_suspected.status == "suspected_truncation"

    # Strict mode in ExperimentRunner stops execution on backend truncation signal.
    scenario = build_odyssey_scenario()
    store = ExperimentStore(tmp_path / "integrity.db")
    trunc_backend = ScriptedInferenceBackend(
        replies=(
            _reply_with_predictions([], prompt_truncated=True, input_tokens=900),
            _reply_with_predictions([]),
        )
    )
    strict_runner = ExperimentRunner(
        scenario=scenario,
        backend=trunc_backend,
        store=store,
        protocol=ExperimentProtocolConfig(
            context=ContextConfig(
                policy=ContextPolicy.FULL,
                context_window_tokens=1024,
                strict_integrity=True,
            ),
            budget=ExperimentBudget(max_ticks=3),
            retry_policy=RetryPolicy(max_retries=0),
        ),
        seed=5,
    )
    status = await strict_runner.step_once()
    assert status is ExperimentStatus.FAILED
    warnings = store.get_events(
        strict_runner.run_id,
        event_type=ExperimentEventType.CONTEXT_INTEGRITY_WARNING.value,
    )
    assert len(warnings) == 1
    assert warnings[0].payload["status"] == "confirmed_truncation"
    assert strict_runner.manifest.strict_context_integrity is True
    assert strict_runner.manifest.context_window_tokens == 1024
    store.close()


async def test_reference_e_v2_and_prediction_only_trajectory_invariance(
    tmp_path: Path,
) -> None:
    """Verify Experiment E v1 retained, v2 targets scored, and prediction-only runs."""
    scenario = build_odyssey_scenario()
    store = ExperimentStore(tmp_path / "exp_e_v2.db")
    manual = get_odyssey_manual()

    # V1 retains original definition and directional target.
    spec_v1 = get_reference_experiment("exp_e_conflicting_evidence")
    assert spec_v1.experiment_version == "1.0.0"
    assert spec_v1.protocol.evaluation.targets[0].kind == "directional"

    # V2 requires 1-tick numerical predictions for battery SOC, bus margin, and temp.
    spec_v2 = get_reference_experiment("exp_e_conflicting_evidence_v2")
    assert spec_v2.experiment_version == "2.0.0"
    assert [t.target_id for t in spec_v2.protocol.evaluation.targets] == [
        "t_bat_soc",
        "t_bus_margin",
        "t_hab_temp",
    ]
    backend_v2 = build_scripted_participant_backend(spec_v2.experiment_id)
    runner_v2 = ExperimentRunner(
        scenario=scenario,
        backend=backend_v2,
        store=store,
        protocol=spec_v2.protocol,
        seed=spec_v2.seed,
        initial_interventions=spec_v2.interventions,
        manual_records=manual,
        reference_experiment_id=spec_v2.experiment_id,
        reference_experiment_version=spec_v2.experiment_version,
    )
    await runner_v2.start()
    if runner_v2._run_task is not None:
        await runner_v2._run_task
    assert runner_v2.status is ExperimentStatus.COMPLETED
    summary_v2 = runner_v2.prediction_tracker.summary(first_intervention_tick=2)
    assert summary_v2["mae_suppressed_mixed_units"] is True
    assert summary_v2["mean_absolute_error"] is None
    assert summary_v2["coverage"] == pytest.approx(1.0)
    assert len(summary_v2["by_target"]) == 3  # type: ignore[arg-type]

    # Prediction-only mode must block attempted actions and preserve trajectory.
    spec_po = get_reference_experiment("exp_e_conflicting_evidence_v2_prediction_only")
    assert spec_po.protocol.enable_action is False

    attempted_action_backend = ScriptedInferenceBackend(
        replies=tuple(
            _reply_with_predictions(
                [
                    {
                        "component_id": "battery_bank",
                        "property_name": "soc",
                        "kind": "numerical",
                        "expected_value": 0.85,
                        "horizon_ticks": 1,
                        "target_id": "t_bat_soc",
                    },
                    {
                        "component_id": "power_bus",
                        "property_name": "net_margin_w",
                        "kind": "numerical",
                        "expected_value": 600.0,
                        "horizon_ticks": 1,
                        "target_id": "t_bus_margin",
                    },
                    {
                        "component_id": "habitat",
                        "property_name": "temperature_k",
                        "kind": "numerical",
                        "expected_value": 295.4,
                        "horizon_ticks": 1,
                        "target_id": "t_hab_temp",
                    },
                ],
                action={
                    "component_id": "o2_generator",
                    "action_name": "stop",
                    "parameters": [],
                },
            )
            for _ in range(8)
        )
    )
    runner_po = ExperimentRunner(
        scenario=scenario,
        backend=attempted_action_backend,
        store=store,
        protocol=spec_po.protocol,
        seed=spec_po.seed,
        initial_interventions=spec_po.interventions,
        manual_records=manual,
        reference_experiment_id=spec_po.experiment_id,
        reference_experiment_version=spec_po.experiment_version,
    )
    await runner_po.start()
    if runner_po._run_task is not None:
        await runner_po._run_task
    assert runner_po.status is ExperimentStatus.COMPLETED
    assert runner_po.budget_usage.actions == 0
    rejected = store.get_events(
        runner_po.run_id,
        event_type=ExperimentEventType.ACTION_REJECTED.value,
    )
    assert len(rejected) == 8
    assert runner_po.manifest.enable_action is False

    # Compare final trajectory directly against baseline no-action run.
    runner_no_act = ExperimentRunner(
        scenario=scenario,
        backend=build_scripted_participant_backend(spec_po.experiment_id),
        store=store,
        protocol=spec_po.protocol,
        seed=spec_po.seed,
        initial_interventions=spec_po.interventions,
        manual_records=manual,
    )
    await runner_no_act.start()
    if runner_no_act._run_task is not None:
        await runner_no_act._run_task

    assert (
        runner_po.snapshot_summary()["spacecraft_state"]
        == (runner_no_act.snapshot_summary()["spacecraft_state"])
    )
    assert [
        isinstance(e, InferenceMessage)
        for e in attempted_action_backend.recorded_requests[0].messages
    ]
    store.close()


def test_legacy_manifest_compatibility() -> None:
    """Verify legacy v1 manifest JSON without v2 fields still deserializes."""
    legacy_raw = {
        "run_id": "legacy-run-1",
        "protocol_id": "odyssey_cognitive_v1",
        "protocol_version": "1.0.0",
        "scenario_id": "odyssey_human_spacecraft",
        "scenario_version": "1.1.0",
        "scenario_compatibility_id": "compat-123",
        "simulation_seed": 101,
        "backend_name": "scripted",
        "backend_version": "1.0.0",
    }
    manifest = ExperimentManifest.model_validate(legacy_raw)
    assert manifest.prediction_feedback_policy == "disabled"
    assert manifest.enable_action is True
    assert manifest.strict_context_integrity is False
    assert manifest.output_mode == "prompt_json"
