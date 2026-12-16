"""Tests for Experiment 01: Knowledge acquisition, isolation, and retention."""

import json
from pathlib import Path

import pytest

from asl.engine import SimulationEngine
from asl.events import ExperimentEventType, ExperimentStore
from asl.experiments import (
    Exp01Config,
    build_exp01_scripted_backend,
    generate_exp01_trial_schedule,
    run_exp01_suite,
    run_exp01_trial,
    save_exp01_report,
)
from asl.inference import InferenceRequest, ScriptedInferenceBackend, ScriptedReply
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
        assert len(manifests) == 6 * 3
        first_run_events = store.get_events(manifests[0].run_id)
        assert len(first_run_events) == 3
        assert (
            first_run_events[0].event_type == ExperimentEventType.PREDICTION_EVALUATED
        )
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
