"""Tests for Experiment 01: Knowledge acquisition, isolation, and retention."""

import json
from pathlib import Path

import pytest

from asl.engine import SimulationEngine
from asl.events import EventVisibility, ExperimentEventType, ExperimentStore
from asl.experiments import (
    EvaluationTarget,
    Exp01ConditionResult,
    Exp01Config,
    Exp01ProbeResult,
    build_exp01_scripted_backend,
    compute_exp01_comparison,
    generate_exp01_trial_schedule,
    run_exp01_suite,
    run_exp01_trial,
    save_exp01_report,
)
from asl.experiments.exp01_knowledge import _extract_probe_prediction
from asl.experiments.schemas import ParticipantResponse
from asl.inference import (
    BackendCapabilities,
    InferenceRequest,
    InferenceResult,
    OpenAICompatibleConfig,
    ScriptedInferenceBackend,
    ScriptedReply,
)
from asl.scenarios.human import build_odyssey_scenario, get_odyssey_manual


def test_odyssey_default_scenario_unchanged_and_custom_efficiency_hidden() -> None:
    """Default Odyssey scenario stays deterministic; custom efficiency is internal."""
    default_a = build_odyssey_scenario()
    default_b = build_odyssey_scenario()
    custom_eff = build_odyssey_scenario(battery_charge_efficiency=0.63)

    assert default_a.compatibility_id == default_b.compatibility_id
    assert default_a.compatibility_id != custom_eff.compatibility_id
    assert default_a.components["battery_bank"].internal_state[
        "charge_efficiency"
    ] == pytest.approx(0.90)
    assert custom_eff.components["battery_bank"].internal_state[
        "charge_efficiency"
    ] == pytest.approx(0.63)
    assert "charge_efficiency" not in custom_eff.components["battery_bank"].properties


def test_zero_leakage_in_manual_telemetry_and_isolated_eval_probes() -> None:
    """Manual, acquisition telemetry, and eval probes never leak charge_efficiency."""
    for rec in get_odyssey_manual():
        text = f"{rec.title} {rec.content}".lower()
        assert "efficiency" not in text
        if rec.component_id == "battery_bank":
            assert "0.90" not in text and "0.9" not in text

    cfg = Exp01Config(seeds=(101,), efficiencies=(0.55, 0.84))
    schedule = generate_exp01_trial_schedule(101, cfg)

    # Identical eval probe built with two different hidden efficiencies must emit
    # identical initial visible Observation and content_hash.
    probe = schedule.eval_probes[0]
    scen_low = build_odyssey_scenario(
        time_step=probe.time_step_s,
        battery_charge_efficiency=0.55,
        initial_electrical_energy_j=probe.initial_energy_j,
        initial_solar_illumination=1.0,
        initial_base_load_w=probe.base_load_w,
        initial_battery_net_power_w=probe.charging_power_w,
    )
    scen_high = build_odyssey_scenario(
        time_step=probe.time_step_s,
        battery_charge_efficiency=0.84,
        initial_electrical_energy_j=probe.initial_energy_j,
        initial_solar_illumination=1.0,
        initial_base_load_w=probe.base_load_w,
        initial_battery_net_power_w=probe.charging_power_w,
    )
    eng_low = SimulationEngine(scen_low, seed=101, run_id="r-low")
    eng_high = SimulationEngine(scen_high, seed=101, run_id="r-high")
    obs_low = eng_low.observe()
    obs_high = eng_high.observe()

    assert obs_low.content_hash == obs_high.content_hash
    assert "charge_efficiency" not in obs_low.components["battery_bank"].properties
    assert "0.55" not in repr(obs_low)
    assert "0.84" not in repr(obs_high)

    # Next-tick energies diverge purely via hidden charge_efficiency.
    s_low = eng_low.step()
    s_high = eng_high.step()
    e0 = probe.initial_energy_j
    dt = probe.time_step_s
    p_chg = probe.charging_power_w
    assert s_low.resources["electrical_energy_j"] == pytest.approx(
        e0 + 0.55 * p_chg * dt
    )
    assert s_high.resources["electrical_energy_j"] == pytest.approx(
        e0 + 0.84 * p_chg * dt
    )


def test_eval_probes_disjoint_from_acquisition_and_identical_schedule() -> None:
    """Eval probes use unseen charging powers, energies, and varying time steps."""
    cfg = Exp01Config(seeds=(101,), efficiencies=(0.60, 0.80))
    sched = generate_exp01_trial_schedule(101, cfg)

    acq_powers = set(sched.acquisition_charge_powers_w)
    eval_powers = {p.charging_power_w for p in sched.eval_probes}
    assert acq_powers.isdisjoint(eval_powers)
    assert max(acq_powers) <= 720.0
    assert min(eval_powers) >= 820.0
    assert {p.time_step_s for p in sched.eval_probes} == {60.0, 120.0, 180.0}
    for probe in sched.eval_probes:
        assert probe.initial_energy_j > sched.acquisition_initial_energy_j


async def test_identical_observations_and_isolated_eval_contexts() -> None:
    """Verify identical evaluation observations and zero cross-probe leakage."""
    from asl.inference import BackendCapabilities, InferenceResult

    recorded_eval_prompts_by_len: dict[int, list[str]] = {}

    base_backend = build_exp01_scripted_backend(prior_efficiency=1.0)

    class _SpyBackend:
        backend_name = base_backend.backend_name
        backend_version = base_backend.backend_version

        def capabilities(self) -> BackendCapabilities:
            return base_backend.capabilities()

        async def generate(self, request: InferenceRequest) -> InferenceResult:
            recorded_eval_prompts_by_len.setdefault(len(request.messages), []).append(
                request.messages[-1].content
            )
            return await base_backend.generate(request)

    cfg = Exp01Config(
        seeds=(101,),
        efficiencies=(0.65,),
        acquisition_cycles=3,
        eval_probe_count=3,
    )
    result = await run_exp01_trial(
        backend=_SpyBackend(),  # type: ignore[arg-type]
        seed=101,
        charge_efficiency=0.65,
        config=cfg,
    )

    none_c = result.conditions["no_prior_experience"]
    full_c = result.conditions["full_history"]
    rem_c = result.conditions["context_removed"]

    assert none_c.context_turns_supplied == 0
    assert rem_c.context_turns_supplied == 0
    assert rem_c.context_removed_after_acquisition is True
    assert full_c.context_turns_supplied == cfg.acquisition_cycles + 1

    # Each eval probe under full_history gets exact 1 system + 4 acq pairs + 1 probe
    # (never accumulating previous eval probes into later eval probes!).
    full_eval_msg_len = 1 + 2 * (cfg.acquisition_cycles + 1) + 1
    assert len(recorded_eval_prompts_by_len[full_eval_msg_len]) == 3

    # Initial energies, powers, and actual outcomes match identically across conditions.
    for idx in range(cfg.eval_probe_count):
        p_none = none_c.probe_results[idx]
        p_full = full_c.probe_results[idx]
        p_rem = rem_c.probe_results[idx]
        assert (
            p_none.initial_energy_j == p_full.initial_energy_j == p_rem.initial_energy_j
        )
        assert (
            p_none.charging_power_w == p_full.charging_power_w == p_rem.charging_power_w
        )
        assert p_none.time_step_s == p_full.time_step_s == p_rem.time_step_s
        assert p_none.actual_energy_j == p_full.actual_energy_j == p_rem.actual_energy_j


async def test_exp01_multi_seed_acquisition_improvement_and_zero_retention(
    tmp_path: Path,
) -> None:
    """Verify acquisition improves predictions and removal drops retention to zero."""
    store = ExperimentStore(tmp_path / "exp01.db")
    try:
        cfg = Exp01Config(
            seeds=(101, 202),
            efficiencies=(0.55, 0.72, 0.84),
            acquisition_cycles=4,
            eval_probe_count=3,
        )
        backend = build_exp01_scripted_backend(prior_efficiency=1.0)
        report = await run_exp01_suite(
            backend=backend,
            config=cfg,
            model_id="scripted-frozen-1.0",
            store=store,
        )

        assert len(report.trials) == 6
        for trial in report.trials:
            eta = trial.true_charge_efficiency
            none_c = trial.conditions["no_prior_experience"]
            full_c = trial.conditions["full_history"]
            rem_c = trial.conditions["context_removed"]

            assert none_c.coverage == pytest.approx(1.0)
            assert full_c.coverage == pytest.approx(1.0)
            assert rem_c.coverage == pytest.approx(1.0)

            # Untrained & context-removed fallback assumes eta = 1.0.
            assert none_c.inferred_efficiency_mae == pytest.approx(
                abs(1.0 - eta), abs=1e-6
            )
            assert rem_c.inferred_efficiency_mae == pytest.approx(
                abs(1.0 - eta), abs=1e-6
            )

            # Full history learns exact charge_efficiency across cycles -> ~0 error.
            assert full_c.inferred_efficiency_mae is not None
            assert full_c.inferred_efficiency_mae < 1e-5
            assert full_c.energy_mae_j is not None
            assert full_c.energy_mae_j < 1.0
            assert full_c.within_tolerance_rate == pytest.approx(1.0)

            comp = trial.comparison
            assert comp.efficiency_error_reduction_full is not None
            assert comp.efficiency_error_reduction_full > 0.1
            assert comp.energy_relative_improvement_full == pytest.approx(1.0, abs=1e-5)
            assert comp.efficiency_retention_ratio == pytest.approx(0.0, abs=1e-6)
            assert comp.energy_retention_ratio == pytest.approx(0.0, abs=1e-6)

        agg = report.aggregate_by_condition
        assert agg["full_history"].mean_inferred_efficiency_mae is not None
        assert agg["full_history"].mean_inferred_efficiency_mae < 1e-5
        assert report.aggregate_comparison.energy_retention_ratio == pytest.approx(
            0.0, abs=1e-6
        )

        saved_path = save_exp01_report(report, tmp_path / "out")
        assert saved_path.is_file()
        loaded_json = json.loads(saved_path.read_text(encoding="utf-8"))
        assert len(loaded_json["trials"]) == 6

        manifests = store.list_experiments()
        # 6 trials * (1 acquisition run + 3 condition runs) = 24 manifests
        assert len(manifests) == 6 * 4
        cond_manifests = [m for m in manifests if m.branch_id != "acquisition"]
        assert len(cond_manifests) == 6 * 3
        first_run_events = store.get_events(cond_manifests[0].run_id)
        event_types = [e.event_type for e in first_run_events]
        assert ExperimentEventType.EXPERIMENT_CREATED in event_types
        assert ExperimentEventType.OBSERVATION_DELIVERED in event_types
        assert ExperimentEventType.INFERENCE_REQUESTED in event_types
        assert ExperimentEventType.INFERENCE_COMPLETED in event_types
        assert event_types.count(ExperimentEventType.PREDICTION_EVALUATED) == 3
        assert ExperimentEventType.EXPERIMENT_COMPLETED in event_types
    finally:
        store.close()


async def test_exp01_missing_abstained_and_invalid_responses_not_dropped() -> None:
    """Verify missing, abstained, and invalid predictions stay tracked in coverage."""
    replies = [
        # Probe 0: abstained
        ScriptedReply(
            text=json.dumps(
                {
                    "observations_acknowledged": ["obs0"],
                    "hypotheses": [],
                    "reported_rationale": "Cannot infer unknown efficiency.",
                    "predictions": [
                        {
                            "component_id": "resources",
                            "property_name": "electrical_energy_j",
                            "kind": "numerical",
                            "expected_value": None,
                            "horizon_ticks": 1,
                            "confidence": 0.0,
                            "target_id": "t_battery_energy_j",
                            "abstain": True,
                        }
                    ],
                    "uncertainty": 1.0,
                    "requested_action": None,
                    "belief_revisions": [],
                    "abstain": True,
                }
            )
        ),
        # Probe 1: missing mandatory prediction
        ScriptedReply(
            text=json.dumps(
                {
                    "observations_acknowledged": ["obs1"],
                    "hypotheses": [],
                    "reported_rationale": "Skipped prediction.",
                    "predictions": [],
                    "uncertainty": 0.5,
                    "requested_action": None,
                    "belief_revisions": [],
                    "abstain": False,
                }
            )
        ),
        # Probe 2: malformed JSON triggers retry then remains invalid
        ScriptedReply(text="{not valid json"),
        ScriptedReply(text="{still broken"),
    ]
    cfg = Exp01Config(
        seeds=(101,),
        efficiencies=(0.72,),
        eval_probe_count=3,
        retry_max=1,
        conditions=("no_prior_experience",),
    )
    res = await run_exp01_trial(
        backend=ScriptedInferenceBackend(replies, native_structured_output=True),
        seed=101,
        charge_efficiency=0.72,
        config=cfg,
    )
    cond = res.conditions["no_prior_experience"]
    assert cond.probe_count == 3
    assert cond.evaluated_count == 0
    assert cond.abstained_count == 1
    assert cond.missing_count == 1
    assert cond.invalid_count == 1
    assert cond.coverage == pytest.approx(0.0)
    assert cond.inferred_efficiency_mae is None


async def test_exp01_opaque_identifiers_and_zero_leakage_in_rendered_requests() -> None:
    """Verify opaque IDs, zero hidden-parameter leakage, and identical eval requests."""
    import re

    captured_by_eff: dict[float, list[InferenceRequest]] = {}
    base_backend = build_exp01_scripted_backend(prior_efficiency=1.0)

    def _make_spy(eff: float) -> object:
        class _Spy:
            backend_name = base_backend.backend_name
            backend_version = base_backend.backend_version

            def capabilities(self) -> BackendCapabilities:
                return base_backend.capabilities()

            async def generate(self, request: InferenceRequest) -> InferenceResult:
                captured_by_eff.setdefault(eff, []).append(request)
                return await base_backend.generate(request)

        return _Spy()

    cfg = Exp01Config(
        seeds=(101,),
        efficiencies=(0.6137, 0.8743),
        acquisition_cycles=3,
        eval_probe_count=3,
    )
    res_low = await run_exp01_trial(
        backend=_make_spy(0.6137),  # type: ignore[arg-type]
        seed=101,
        charge_efficiency=0.6137,
        config=cfg,
    )
    res_high = await run_exp01_trial(
        backend=_make_spy(0.8743),  # type: ignore[arg-type]
        seed=101,
        charge_efficiency=0.8743,
        config=cfg,
    )

    forbidden_tokens = (
        "0.6137",
        "0.8743",
        "6137",
        "8743",
        "charge_efficiency",
        "discharge_efficiency",
        "internal_state",
        "exp01-acq",
        "exp01-eval",
        "no_prior_experience",
        "full_history",
        "context_removed",
    )

    for eff, reqs in captured_by_eff.items():
        assert len(reqs) == (cfg.acquisition_cycles + 1) + 3 * cfg.eval_probe_count
        for req in reqs:
            assert re.fullmatch(r"req-[0-9a-f]{12}", req.request_id)
            serialized = json.dumps(
                {
                    "request_id": req.request_id,
                    "model_id": req.model_id,
                    "messages": [
                        {"role": m.role, "content": m.content}
                        for m in req.messages
                        if m.role != "assistant"
                    ],
                    "response_schema": (
                        req.response_schema.schema if req.response_schema else None
                    ),
                }
            )
            for tok in forbidden_tokens:
                assert tok not in serialized, f"Leaked {tok!r} in {eff} request"

    # Observation IDs must be opaque sim-<hex>:main:obs<n> without seed/eff/condition.
    for obs_id in res_low.acquisition_observation_ids:
        assert re.fullmatch(r"sim-[0-9a-f]{12}:main:obs\d+", obs_id)

    # Without acquisition history (no_prior_experience and context_removed),
    # normalizing only the opaque observation_id yields byte-for-byte identical
    # rendered messages across different hidden efficiencies.
    obs_id_re = re.compile(r"sim-[0-9a-f]{12}:main:obs\d+")
    for cond_name in ("no_prior_experience", "context_removed"):
        cond_low = res_low.conditions[cond_name]  # type: ignore[index]
        cond_high = res_high.conditions[cond_name]  # type: ignore[index]
        for p_low, p_high in zip(
            cond_low.probe_results, cond_high.probe_results, strict=True
        ):
            assert p_low.observation_content_hash == p_high.observation_content_hash
            assert (
                p_low.participant_visible_observation["resources"]
                == p_high.participant_visible_observation["resources"]
            )
            assert p_low.actual_energy_j != pytest.approx(p_high.actual_energy_j)
            msgs_low = [
                {
                    "role": m["role"],
                    "content": obs_id_re.sub("SIM_OBS_ID", m["content"]),
                }
                for m in p_low.attempts[0].messages
            ]
            msgs_high = [
                {
                    "role": m["role"],
                    "content": obs_id_re.sub("SIM_OBS_ID", m["content"]),
                }
                for m in p_high.attempts[0].messages
            ]
            assert msgs_low == msgs_high


def test_exp01_extract_probe_prediction_strict_validation() -> None:
    """Verify _extract_probe_prediction validates all target fields and conflicts."""
    target = EvaluationTarget(
        target_id="t_battery_energy_j",
        component_id="resources",
        property_name="electrical_energy_j",
        unit="J",
        kind="numerical",
        horizon_ticks=1,
        mandatory=True,
    )

    def _resp(
        preds: list[dict[str, object]], *, abstain: bool = False
    ) -> ParticipantResponse:
        return ParticipantResponse.model_validate(
            {
                "observations_acknowledged": ["obs0"],
                "hypotheses": [],
                "reported_rationale": "test",
                "predictions": preds,
                "uncertainty": 0.1,
                "requested_action": None,
                "belief_revisions": [],
                "abstain": abstain,
            }
        )

    # 1. Matching target_id with wrong component_id -> invalid
    status, val, _, err = _extract_probe_prediction(
        parsed_response=_resp(
            [
                {
                    "component_id": "battery_bank",
                    "property_name": "electrical_energy_j",
                    "kind": "numerical",
                    "expected_value": 100.0,
                    "horizon_ticks": 1,
                    "confidence": 0.8,
                    "target_id": "t_battery_energy_j",
                    "abstain": False,
                }
            ]
        ),
        parse_error=None,
        target=target,
    )
    assert status == "invalid"
    assert val is None
    assert err is not None and "component_id" in err

    # 2. Matching target_id with wrong property_name -> invalid
    status, _, _, err = _extract_probe_prediction(
        parsed_response=_resp(
            [
                {
                    "component_id": "resources",
                    "property_name": "soc",
                    "kind": "numerical",
                    "expected_value": 0.5,
                    "horizon_ticks": 1,
                    "confidence": 0.8,
                    "target_id": "t_battery_energy_j",
                    "abstain": False,
                }
            ]
        ),
        parse_error=None,
        target=target,
    )
    assert status == "invalid"
    assert err is not None and "property_name" in err

    # 3. Matching target_id with wrong kind or horizon_ticks -> invalid
    status, _, _, err = _extract_probe_prediction(
        parsed_response=_resp(
            [
                {
                    "component_id": "resources",
                    "property_name": "electrical_energy_j",
                    "kind": "directional",
                    "expected_value": "increase",
                    "horizon_ticks": 2,
                    "confidence": 0.8,
                    "target_id": "t_battery_energy_j",
                    "abstain": False,
                }
            ]
        ),
        parse_error=None,
        target=target,
    )
    assert status == "invalid"
    assert err is not None and "kind" in err and "horizon_ticks" in err

    # 4. Mismatch checked even when abstain=True -> invalid
    status, _, _, _ = _extract_probe_prediction(
        parsed_response=_resp(
            [
                {
                    "component_id": "battery_bank",
                    "property_name": "soc",
                    "kind": "numerical",
                    "expected_value": None,
                    "horizon_ticks": 1,
                    "confidence": 0.0,
                    "target_id": "t_battery_energy_j",
                    "abstain": True,
                }
            ]
        ),
        parse_error=None,
        target=target,
    )
    assert status == "invalid"

    # 5. Conflicting non-None target_id for the same component/property -> invalid
    status, _, _, err = _extract_probe_prediction(
        parsed_response=_resp(
            [
                {
                    "component_id": "resources",
                    "property_name": "electrical_energy_j",
                    "kind": "numerical",
                    "expected_value": 100.0,
                    "horizon_ticks": 1,
                    "confidence": 0.8,
                    "target_id": "t_wrong_id",
                    "abstain": False,
                }
            ]
        ),
        parse_error=None,
        target=target,
    )
    assert status == "invalid"
    assert err is not None and "Conflicting target_id" in err

    # 6. Duplicate predictions -> duplicate
    status, _, _, _ = _extract_probe_prediction(
        parsed_response=_resp(
            [
                {
                    "component_id": "resources",
                    "property_name": "electrical_energy_j",
                    "kind": "numerical",
                    "expected_value": 100.0,
                    "horizon_ticks": 1,
                    "confidence": 0.8,
                    "target_id": "t_battery_energy_j",
                    "abstain": False,
                },
                {
                    "component_id": "resources",
                    "property_name": "electrical_energy_j",
                    "kind": "numerical",
                    "expected_value": 105.0,
                    "horizon_ticks": 1,
                    "confidence": 0.8,
                    "target_id": None,
                    "abstain": False,
                },
            ]
        ),
        parse_error=None,
        target=target,
    )
    assert status == "duplicate"

    # 7. Valid match (target_id=None with exact fields) -> evaluated
    status, val, _, err = _extract_probe_prediction(
        parsed_response=_resp(
            [
                {
                    "component_id": "resources",
                    "property_name": "electrical_energy_j",
                    "kind": "numerical",
                    "expected_value": 12345.0,
                    "horizon_ticks": 1,
                    "confidence": 0.9,
                    "target_id": None,
                    "abstain": False,
                }
            ]
        ),
        parse_error=None,
        target=target,
    )
    assert status == "evaluated"
    assert val == pytest.approx(12345.0)
    assert err is None


def _make_probe_result(
    idx: int,
    *,
    status: str = "evaluated",
    eff_err: float | None = 0.1,
    e_err: float | None = 1000.0,
) -> Exp01ProbeResult:
    return Exp01ProbeResult(
        probe_index=idx,
        observation_id=f"sim-000000000000:main:obs{idx}",
        initial_energy_j=10_000_000.0,
        charging_power_w=900.0,
        time_step_s=60.0,
        actual_energy_j=10_040_000.0,
        predicted_energy_j=10_040_000.0 if status == "evaluated" else None,
        inferred_efficiency=0.75 if status == "evaluated" else None,
        efficiency_abs_error=eff_err if status == "evaluated" else None,
        energy_abs_error_j=e_err if status == "evaluated" else None,
        within_tolerance=(e_err is not None and e_err <= 1500.0)
        if status == "evaluated"
        else None,
        persistence_energy_error_j=40_000.0,
        ideal_efficiency_energy_error_j=14_000.0,
        status=status,  # type: ignore[arg-type]
    )


def _make_cond_result(
    condition: str,
    probes: list[Exp01ProbeResult],
) -> Exp01ConditionResult:
    evaluated = [p for p in probes if p.status == "evaluated"]
    return Exp01ConditionResult(
        condition=condition,  # type: ignore[arg-type]
        run_id=f"run-{condition}",
        probe_count=len(probes),
        evaluated_count=len(evaluated),
        missing_count=sum(1 for p in probes if p.status == "missing"),
        abstained_count=sum(1 for p in probes if p.status == "abstained"),
        invalid_count=sum(1 for p in probes if p.status == "invalid"),
        duplicate_count=sum(1 for p in probes if p.status == "duplicate"),
        coverage=len(evaluated) / len(probes) if probes else 0.0,
        inferred_efficiency_mae=(
            sum(p.efficiency_abs_error or 0.0 for p in evaluated) / len(evaluated)
            if evaluated
            else None
        ),
        energy_mae_j=(
            sum(p.energy_abs_error_j or 0.0 for p in evaluated) / len(evaluated)
            if evaluated
            else None
        ),
        probe_results=probes,
    )


def test_exp01_matched_probe_comparison_prevents_coverage_bias() -> None:
    """Incomplete coverage on hard probes must not manufacture fake improvement."""
    none_c = _make_cond_result(
        "no_prior_experience",
        [
            _make_probe_result(0, eff_err=0.01, e_err=100.0),
            _make_probe_result(1, eff_err=0.50, e_err=10_000.0),
            _make_probe_result(2, eff_err=0.50, e_err=10_000.0),
        ],
    )
    full_c = _make_cond_result(
        "full_history",
        [
            _make_probe_result(0, eff_err=0.01, e_err=100.0),
            _make_probe_result(1, status="abstained", eff_err=None, e_err=None),
            _make_probe_result(2, status="invalid", eff_err=None, e_err=None),
        ],
    )
    comp = compute_exp01_comparison(
        {
            "no_prior_experience": none_c,
            "full_history": full_c,
        }
    )
    assert comp.total_probe_count == 3
    assert comp.matched_full_probe_count == 1
    assert comp.matched_full_coverage == pytest.approx(1.0 / 3.0)
    assert comp.coverage_by_condition["no_prior_experience"] == pytest.approx(1.0)
    assert comp.coverage_by_condition["full_history"] == pytest.approx(1.0 / 3.0)
    assert comp.efficiency_error_reduction_full == pytest.approx(0.0)
    assert comp.energy_error_reduction_full_j == pytest.approx(0.0)


def test_exp01_three_way_matched_retention_and_undefined_retention() -> None:
    """Retention uses 3-way matched probes and is undefined without improvement."""
    none_c = _make_cond_result(
        "no_prior_experience",
        [
            _make_probe_result(0, eff_err=0.40, e_err=4_000.0),
            _make_probe_result(1, eff_err=0.40, e_err=4_000.0),
            _make_probe_result(2, eff_err=0.40, e_err=4_000.0),
        ],
    )
    full_c = _make_cond_result(
        "full_history",
        [
            _make_probe_result(0, eff_err=0.10, e_err=1_000.0),
            _make_probe_result(1, eff_err=0.00, e_err=0.0),
            _make_probe_result(2, status="missing", eff_err=None, e_err=None),
        ],
    )
    rem_c = _make_cond_result(
        "context_removed",
        [
            _make_probe_result(0, eff_err=0.25, e_err=2_500.0),
            _make_probe_result(1, status="duplicate", eff_err=None, e_err=None),
            _make_probe_result(2, eff_err=0.10, e_err=1_000.0),
        ],
    )
    comp = compute_exp01_comparison(
        {
            "no_prior_experience": none_c,
            "full_history": full_c,
            "context_removed": rem_c,
        }
    )
    assert comp.matched_full_probe_count == 2
    assert comp.matched_removed_probe_count == 2
    assert comp.matched_retention_probe_count == 1
    assert comp.efficiency_retention_defined is True
    assert comp.energy_retention_defined is True
    # Strictly on probe 0: (0.40 - 0.25) / (0.40 - 0.10) = 0.5
    assert comp.efficiency_retention_ratio == pytest.approx(0.5)
    assert comp.energy_retention_ratio == pytest.approx(0.5)

    # Zero improvement -> retention undefined
    no_gain_comp = compute_exp01_comparison(
        {
            "no_prior_experience": _make_cond_result(
                "no_prior_experience",
                [_make_probe_result(0, eff_err=0.20, e_err=2_000.0)],
            ),
            "full_history": _make_cond_result(
                "full_history",
                [_make_probe_result(0, eff_err=0.20, e_err=2_000.0)],
            ),
            "context_removed": _make_cond_result(
                "context_removed",
                [_make_probe_result(0, eff_err=0.20, e_err=2_000.0)],
            ),
        }
    )
    assert no_gain_comp.efficiency_retention_defined is False
    assert no_gain_comp.energy_retention_defined is False
    assert no_gain_comp.efficiency_retention_ratio is None
    assert no_gain_comp.energy_retention_ratio is None


async def test_exp01_auditable_records_visibility_and_secret_exclusion(
    tmp_path: Path,
) -> None:
    """Verify full auditability, visibility separation, and secret exclusion."""
    valid_reply = json.dumps(
        {
            "observations_acknowledged": ["obs0"],
            "hypotheses": ["h"],
            "reported_rationale": "r",
            "predictions": [
                {
                    "component_id": "resources",
                    "property_name": "electrical_energy_j",
                    "kind": "numerical",
                    "expected_value": 12_000_000.0,
                    "horizon_ticks": 1,
                    "confidence": 0.8,
                    "target_id": "t_battery_energy_j",
                    "abstain": False,
                }
            ],
            "uncertainty": 0.2,
            "requested_action": None,
            "belief_revisions": [],
            "abstain": False,
        }
    )
    # 1st acq cycle fails once then succeeds; 1st eval probe fails once then succeeds.
    replies = [
        ScriptedReply(text="{broken-acq", input_tokens=10, output_tokens=5),
        ScriptedReply(text=valid_reply, input_tokens=12, output_tokens=8),
        ScriptedReply(text=valid_reply, input_tokens=14, output_tokens=9),
        ScriptedReply(text=valid_reply, input_tokens=16, output_tokens=10),
        ScriptedReply(text="{broken-eval", input_tokens=11, output_tokens=4),
        ScriptedReply(text=valid_reply, input_tokens=15, output_tokens=9),
    ]
    backend = ScriptedInferenceBackend(replies, native_structured_output=True)
    # Attach an OpenAICompatibleConfig with credentials to test secret exclusion.
    backend.config = OpenAICompatibleConfig(  # type: ignore[attr-defined]
        base_url="https://user:secretpass@api.example.com/v1?api_key=queryleak",
        model_id="test-model",
        api_key="sk-super-secret-9999",
    )

    store = ExperimentStore(tmp_path / "audit.db")
    try:
        cfg = Exp01Config(
            seeds=(101,),
            efficiencies=(0.72,),
            acquisition_cycles=2,
            eval_probe_count=1,
            retry_max=1,
            conditions=("full_history",),
        )
        report = await run_exp01_suite(
            backend=backend,
            config=cfg,
            model_id="test-model",
            store=store,
        )
        report_path = save_exp01_report(report, tmp_path / "out")
        report_text = report_path.read_text(encoding="utf-8")

        default_compat = build_odyssey_scenario().compatibility_id
        trial = report.trials[0]
        assert trial.acquisition_scenario is not None
        assert trial.acquisition_scenario.compatibility_id != default_compat
        assert len(trial.acquisition_cycles) == 3
        assert trial.acquisition_cycles[0].retry_count == 1
        assert trial.acquisition_cycles[0].parse_failure_count == 1
        assert len(trial.acquisition_cycles[0].attempts) == 2

        full_cond = trial.conditions["full_history"]
        assert full_cond.total_retries == 1
        assert full_cond.total_parse_failures == 1
        assert full_cond.total_inference_attempts == 2
        assert full_cond.total_usage.input_tokens == 26
        probe_scen = full_cond.probe_results[0].probe_scenario
        assert probe_scen is not None
        assert probe_scen.compatibility_id != default_compat

        manifests = store.list_experiments()
        assert len(manifests) == 2
        acq_manifest = next(m for m in manifests if m.branch_id == "acquisition")
        cond_manifest = next(m for m in manifests if m.branch_id == "full_history")
        assert (
            acq_manifest.scenario_compatibility_id
            == trial.acquisition_scenario.compatibility_id
        )
        assert cond_manifest.scenario_compatibility_id == probe_scen.compatibility_id
        assert cond_manifest.parent_run_id == acq_manifest.run_id
        assert acq_manifest.backend_endpoint == "https://api.example.com/v1"

        for manifest in manifests:
            events = store.get_events(manifest.run_id)
            participant_events = [
                e for e in events if e.visibility == EventVisibility.PARTICIPANT
            ]
            assert participant_events
            for pe in participant_events:
                pe_text = json.dumps(pe.payload)
                assert "charge_efficiency" not in pe_text
                assert "internal_state" not in pe_text
                assert "actual_energy_j" not in pe_text

        for secret in ("sk-super-secret-9999", "secretpass", "queryleak"):
            assert secret not in report_text
            for manifest in manifests:
                assert secret not in manifest.model_dump_json()
                for evt in store.get_events(manifest.run_id):
                    assert secret not in evt.model_dump_json()
    finally:
        store.close()
