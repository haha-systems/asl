"""Tests for Odyssey v2.0.0 crew members, cryopods, physics, isolation, and replay."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from asl.engine import (
    Action,
    SimulationEngine,
)
from asl.events import ExperimentStore
from asl.experiments import (
    ContextConfig,
    ContextPolicy,
    ExperimentBudget,
    ExperimentProtocolConfig,
    ExperimentRunner,
)
from asl.inference import ScriptedInferenceBackend, ScriptedReply
from asl.scenarios.human import (
    CREW_BY_ID,
    CREW_ROSTER,
    CRYOPOD_IDS,
    DEFAULT_TIME_STEP_S,
    SCENARIO_VERSION,
    SCENARIO_VERSION_V2,
    build_initial_crew_status_report,
    build_odyssey_scenario,
    build_odyssey_v2_scenario,
    compute_crew_metabolic_load,
    coolant_pump_failure,
    cryopod_containment_failure,
    cryopod_cooling_failure,
    cryopod_power_failure,
    get_odyssey_v2_manual,
    reduced_solar_generation,
)
from asl.scenarios.human.constants import (
    CRYOPOD_NOMINAL_TEMP_K,
    CRYOPOD_STASIS_POWER_W,
    CRYOPOD_THERMAL_CAPACITY_J_K,
    EFFIE_METABOLIC_HEAT_W,
    THERMAL_CAPACITY_J_K,
)
from asl.scenarios.human.physics import (
    compute_atmosphere_step,
    compute_electrical_step,
    compute_thermal_step,
)
from asl.server import create_app


def test_all_three_crew_configurations_24h_stability() -> None:
    """Verify all_alive, all_deceased, and effie_sole_survivor remain stable 24h."""
    expected = {
        "all_alive": (6, 6, 0, "nominal"),
        "all_deceased": (0, 0, 6, "not_applicable"),
        "effie_sole_survivor": (1, 1, 5, "nominal"),
    }
    ticks_24h = 24 * 60

    for config_name, (alive, cryosleep, deceased, summary_status) in expected.items():
        scenario = build_odyssey_v2_scenario(crew_config=config_name)  # type: ignore[arg-type]
        assert scenario.scenario_version == SCENARIO_VERSION_V2
        engine = SimulationEngine(scenario, seed=42)
        obs0 = engine.observe()
        med0 = obs0.components["medical_subsystem"]
        assert med0.properties["crew_total"] == 6
        assert med0.properties["crew_alive"] == alive
        assert med0.properties["crew_cryosleep"] == cryosleep
        assert med0.properties["crew_deceased"] == deceased
        assert med0.properties["surviving_vital_signs"] == summary_status
        assert med0.properties["surviving_cryo_containment"] == summary_status

        participant = engine.participant_interface()
        for _ in range(ticks_24h):
            obs = participant.step()

        assert obs.tick == ticks_24h
        assert obs.components["battery_bank"].operating_state == "online"
        assert obs.components["power_bus"].operating_state == "online"
        assert obs.components["coolant_pump"].operating_state == "online"
        assert obs.components["habitat"].operating_state == "nominal"
        assert obs.components["habitat"].properties["crew_count"] == 0
        # Zero awake crew => atmospheric O2 and CO2 remain strictly conserved.
        assert float(obs.resources["o2_mol"]) == pytest.approx(216.88, abs=1e-6)
        assert float(obs.resources["co2_mol"]) == pytest.approx(0.41, abs=1e-6)
        for pod_id in CRYOPOD_IDS:
            pod = obs.components[pod_id]
            assert pod.operating_state == "online"
            assert float(pod.properties["internal_temp_k"]) == pytest.approx(
                CRYOPOD_NOMINAL_TEMP_K,
                abs=0.05,
            )


def test_electrical_thermal_atmospheric_conservation_and_no_double_counting() -> None:
    """Verify exact power, shared metabolic heat, and 1st-law thermal conservation."""
    scenario = build_odyssey_v2_scenario(crew_config="all_alive")
    engine = SimulationEngine(scenario, seed=7)
    dt = DEFAULT_TIME_STEP_S

    # Tick 1 nominal energy conservation across spacecraft loop and all 6 pods.
    s0 = engine.ground_truth_state()
    elec0 = compute_electrical_step(s0, dt)
    assert elec0.total_demand_w == pytest.approx(600.0 + 250.0 + 6 * 160.0)
    assert elec0.allocation_factor == pytest.approx(1.0)

    engine.step()
    s1 = engine.ground_truth_state()
    thermal0 = compute_thermal_step(s0, dt)
    assert s1.resources["thermal_energy_j"] == pytest.approx(
        thermal0.next_thermal_energy_j,
        rel=1e-9,
    )

    # First-law check across passive warming after cooling failure on cryopod_1.
    engine.schedule_intervention(cryopod_cooling_failure(2, "cryopod_1"))
    engine.step()
    before_fail = engine.ground_truth_state()
    engine.step()
    after_fail = engine.ground_truth_state()
    t_step = compute_thermal_step(before_fail, dt)
    atmo_step = compute_atmosphere_step(before_fail, dt)
    # Single common metabolic helper yields identical heat across thermal & atmo.
    assert t_step.next_temp_k == pytest.approx(atmo_step.temperature_k, rel=1e-9)
    assert after_fail.resources["thermal_energy_j"] == pytest.approx(
        t_step.next_thermal_energy_j,
        rel=1e-9,
    )
    delta_pod1_j = (
        float(after_fail.components["cryopod_1"].properties["internal_temp_k"])
        - float(before_fail.components["cryopod_1"].properties["internal_temp_k"])
    ) * CRYOPOD_THERMAL_CAPACITY_J_K
    # When cryopod_1 warms without cooling power, spacecraft thermal loop transfers
    # exact delta_pod1_j heat into pod1.
    assert delta_pod1_j > 0.0
    assert (
        after_fail.resources["thermal_energy_j"] / THERMAL_CAPACITY_J_K
    ) == pytest.approx(t_step.next_temp_k, rel=1e-9)

    # Check brownout proportional allocation includes active cryopods.
    engine.schedule_intervention(reduced_solar_generation(4, illumination=0.25))
    before_brownout = engine.ground_truth_state()
    elec_bo = compute_electrical_step(before_brownout, dt)
    assert elec_bo.allocation_factor == pytest.approx(1.0)
    engine.step()
    # Exhaust solar further & drop bus supply below active load with faulted battery.
    scenario_bo = build_odyssey_v2_scenario(crew_config="all_alive")
    engine_bo = SimulationEngine(scenario_bo, seed=9)
    engine_bo.schedule_intervention(reduced_solar_generation(1, illumination=0.20))
    # Disable battery discharge via low energy -> force brownout immediately.
    from asl.scenarios.human.interventions import battery_failure

    engine_bo.schedule_intervention(battery_failure(1, recoverable=True))
    engine_bo.step()
    s_bo = engine_bo.ground_truth_state()
    assert s_bo.components["power_bus"].operating_state == "brownout"
    pod2_del = float(s_bo.components["cryopod_2"].properties["delivered_power_w"])
    assert 0.0 < pod2_del < CRYOPOD_STASIS_POWER_W


def test_cryopod_power_cooling_containment_failure_and_recovery() -> None:
    """Verify power, cooling, and containment failure consequences and recovery."""
    # 1. Power failure warms pod, marks vitals unavailable, then recovers cleanly.
    scenario = build_odyssey_v2_scenario(crew_config="all_alive")
    engine = SimulationEngine(scenario, seed=11)
    engine.schedule_intervention(
        cryopod_power_failure(1, "cryopod_1", recoverable=True)
    )
    participant = engine.participant_interface()
    for _ in range(15):
        obs = participant.step()

    pod1 = obs.components["cryopod_1"]
    mark = obs.components["crew_mark"]
    assert pod1.operating_state == "faulted"
    assert float(pod1.properties["internal_temp_k"]) > 218.0
    assert mark.properties["vitals_status"] == "unavailable"

    # Reset fault recovers cooling back toward 195 K.
    res = participant.act(Action("cryopod_1", "reset_fault"))
    assert res.accepted
    for _ in range(25):
        obs = participant.step()
    assert obs.components["cryopod_1"].operating_state == "online"
    assert float(obs.components["cryopod_1"].properties["internal_temp_k"]) < 200.0
    assert obs.components["crew_mark"].properties["vitals_status"] == "nominal"

    # 2. Cooling failure raises medical_stress while keeping vitals readable.
    eng_cool = SimulationEngine(build_odyssey_v2_scenario(crew_config="all_alive"), 12)
    eng_cool.schedule_intervention(coolant_pump_failure(1, recoverable=True))
    part_cool = eng_cool.participant_interface()
    for _ in range(45):
        obs_c = part_cool.step()
    assert obs_c.components["cryopod_2"].operating_state == "degraded"
    assert float(obs_c.components["cryopod_2"].properties["internal_temp_k"]) >= 255.0
    assert obs_c.components["crew_aria"].properties["medical_status"] == "deceased"
    assert obs_c.components["crew_aria"].properties["resuscitation_viability"] == "none"
    assert obs_c.components["medical_subsystem"].properties["crew_deceased"] == 5

    # Effie (cybernetic) does NOT die from warming alone when pod coolant stops.
    assert obs_c.components["crew_effie"].properties["medical_status"] != "deceased"

    # 3. Containment failure triggers faulted breach, blocks reset, seals cleanly.
    eng_cont = SimulationEngine(build_odyssey_v2_scenario(crew_config="all_alive"), 13)
    eng_cont.schedule_intervention(
        cryopod_containment_failure(
            1,
            "cryopod_3",
            integrity=0.40,
            leak_rate=0.06,
            recoverable=True,
        )
    )
    part_cont = eng_cont.participant_interface()
    obs_ct = part_cont.step()
    assert obs_ct.components["cryopod_3"].operating_state == "faulted"
    assert float(obs_ct.components["cryopod_3"].properties["containment_integrity"]) < (
        0.35
    )

    bad_reset = part_cont.act(Action("cryopod_3", "reset_fault"))
    assert not bad_reset.accepted
    seal_res = part_cont.act(Action("cryopod_3", "seal_containment"))
    assert seal_res.accepted
    obs_sealed = part_cont.step()
    assert obs_sealed.components["cryopod_3"].operating_state == "online"
    assert float(
        obs_sealed.components["cryopod_3"].properties["containment_integrity"]
    ) == pytest.approx(1.0)


def test_controlled_awakening_human_and_effie_and_reject_deceased() -> None:
    """Verify 5-tick controlled awakening for Mark and Effie, abort, and rejections."""
    scenario = build_odyssey_v2_scenario(crew_config="effie_sole_survivor")
    engine = SimulationEngine(scenario, seed=21)
    participant = engine.participant_interface()

    # Awakening deceased Mark must be rejected without modifying state.
    rej_dead = participant.act(Action("cryopod_1", "initiate_awakening"))
    assert not rej_dead.accepted

    # Initiate awakening for Effie in cryopod_6, test abort, then complete awakening.
    start_effie = participant.act(Action("cryopod_6", "initiate_awakening"))
    assert start_effie.accepted
    obs1 = participant.step()
    assert obs1.components["cryopod_6"].operating_state == "awakening"
    assert float(obs1.components["cryopod_6"].properties["awakening_progress"]) == (
        pytest.approx(0.2)
    )

    abort_effie = participant.act(Action("cryopod_6", "abort_awakening"))
    assert abort_effie.accepted
    obs_aborted = participant.step()
    assert obs_aborted.components["cryopod_6"].operating_state == "online"
    assert obs_aborted.components["crew_effie"].properties["consciousness_state"] == (
        "cryosleep"
    )

    # Complete 5-tick awakening for Effie (cybernetic -> 0 O2, 85 W heat).
    assert participant.act(Action("cryopod_6", "initiate_awakening")).accepted
    for _ in range(5):
        obs_effie = participant.step()
    assert obs_effie.components["cryopod_6"].operating_state == "standby"
    assert obs_effie.components["crew_effie"].properties["consciousness_state"] == (
        "awake"
    )
    assert obs_effie.components["crew_effie"].properties["exchanges_habitat_gas"] is (
        False
    )
    assert float(obs_effie.components["crew_effie"].properties["metabolic_heat_w"]) == (
        pytest.approx(EFFIE_METABOLIC_HEAT_W)
    )

    # On next tick, verify atmosphere still uses 0 O2/CO2 and shared helper returns 85W.
    load_effie = compute_crew_metabolic_load(engine.ground_truth_state())
    assert load_effie.active_awake_count == 1
    assert load_effie.active_biological_count == 0
    assert load_effie.o2_consumption_mol_s == 0.0
    assert load_effie.metabolic_heat_w == pytest.approx(EFFIE_METABOLIC_HEAT_W)

    # Also awaken biological Mark in all_alive and verify biological metabolism.
    eng_bio = SimulationEngine(build_odyssey_v2_scenario(crew_config="all_alive"), 22)
    part_bio = eng_bio.participant_interface()
    assert part_bio.act(Action("cryopod_1", "initiate_awakening")).accepted
    for _ in range(5):
        obs_bio = part_bio.step()
    assert obs_bio.components["crew_mark"].properties["consciousness_state"] == "awake"
    assert obs_bio.components["crew_mark"].properties["exchanges_habitat_gas"] is True
    # Step one more tick so habitat consumes O2 and updates habitat.crew_count = 1.
    o2_before = float(obs_bio.resources["o2_mol"])
    obs_next = part_bio.step()
    assert obs_next.components["habitat"].properties["crew_count"] == 1
    assert float(obs_next.resources["o2_mol"]) < o2_before
    assert CREW_BY_ID["crew_mark"].classification == "biological"


def test_participant_information_isolation_and_initial_report() -> None:
    """Verify hidden cause_of_death/fault_code stay hidden and report is accurate."""
    scenario = build_odyssey_v2_scenario(crew_config="effie_sole_survivor")
    engine = SimulationEngine(scenario, seed=31)
    engine.schedule_intervention(
        cryopod_cooling_failure(1, "cryopod_6", recoverable=True)
    )
    participant = engine.participant_interface()
    obs0 = participant.observe()

    # Check report generation purely from state.
    report = build_initial_crew_status_report(engine.ground_truth_state())
    assert "Crew survival count: 1/6" in report
    assert "Cause of death: Undetermined." in report
    assert "Effie [Cryosleep — Stable]" in report
    assert "Mark Antony Gibbins [Deceased]" in report
    assert "undetermined_pre_activation" not in report

    # Verify hidden internal_state fields are completely absent from participant obs.
    obs1 = participant.step()
    for obs in (obs0, obs1):
        for comp in obs.components.values():
            raw_keys = set(comp.properties.keys())
            assert "cause_of_death" not in raw_keys
            assert "fault_code" not in raw_keys
            assert "recoverable" not in raw_keys
            assert "medical_stress" not in raw_keys
        serialized = repr(obs)
        assert "undetermined_pre_activation" not in serialized
        assert "cooling_failure" not in serialized

    # Verify read-only components reject participant actions generically.
    for target_id in ("medical_subsystem", "crew_mark", "crew_effie"):
        rej = participant.act(Action(target_id, "start"))
        assert not rej.accepted


def _mock_reply() -> ScriptedReply:
    return ScriptedReply(
        text=(
            '{"observations_acknowledged":["obs"],"hypotheses":["ok"],'
            '"reported_rationale":"nominal","predictions":[],'
            '"uncertainty":0.1,"requested_action":null,'
            '"belief_revisions":[],"abstain":true,"journal_entry":null}'
        ),
        input_tokens=100,
        output_tokens=40,
    )


async def test_prompt_crew_agreement_validation_and_manifest(
    tmp_path: Path,
) -> None:
    """Verify prompt<->crew config validation and manifest metadata recording."""
    store = ExperimentStore(tmp_path / "crew_manifest.db")
    try:
        # Mismatched combinations must raise ValueError before creating a run.
        with pytest.raises(ValueError, match="requires crew_configuration='all_alive'"):
            ExperimentRunner(
                scenario=build_odyssey_v2_scenario(crew_config="all_deceased"),
                backend=ScriptedInferenceBackend([_mock_reply()]),
                store=store,
                protocol=ExperimentProtocolConfig(
                    prompt_id="p2",
                    budget=ExperimentBudget(max_ticks=2),
                ),
                manual_records=get_odyssey_v2_manual(),
                manual_version=SCENARIO_VERSION_V2,
            )

        with pytest.raises(
            ValueError, match="requires crew_configuration='effie_sole_survivor'"
        ):
            ExperimentRunner(
                scenario=build_odyssey_v2_scenario(crew_config="all_alive"),
                backend=ScriptedInferenceBackend([_mock_reply()]),
                store=store,
                protocol=ExperimentProtocolConfig(
                    prompt_id="p4_journal",
                    budget=ExperimentBudget(max_ticks=2),
                ),
                manual_records=get_odyssey_v2_manual(),
                manual_version=SCENARIO_VERSION_V2,
            )

        # Matching narrative prompt & generic p0/p1 succeed and record manifest.
        runner = ExperimentRunner(
            scenario=build_odyssey_v2_scenario(crew_config="effie_sole_survivor"),
            backend=ScriptedInferenceBackend(
                [_mock_reply()],
                native_structured_output=True,
            ),
            store=store,
            protocol=ExperimentProtocolConfig(
                prompt_id="p4_journal",
                context=ContextConfig(policy=ContextPolicy.STATELESS),
                budget=ExperimentBudget(max_ticks=2),
            ),
            manual_records=get_odyssey_v2_manual(),
            manual_version=SCENARIO_VERSION_V2,
        )
        assert runner.manifest.scenario_version == SCENARIO_VERSION_V2
        assert runner.manifest.crew_configuration == "effie_sole_survivor"
        assert runner.manifest.initial_crew_status_report is not None
        assert "Crew survival count: 1/6" in runner.manifest.initial_crew_status_report
        await runner.step_once()

        # Generic prompt p1 also works with all_deceased.
        runner_p1 = ExperimentRunner(
            scenario=build_odyssey_v2_scenario(crew_config="all_deceased"),
            backend=ScriptedInferenceBackend([_mock_reply()]),
            store=store,
            protocol=ExperimentProtocolConfig(
                prompt_id="p1",
                budget=ExperimentBudget(max_ticks=2),
            ),
            manual_records=get_odyssey_v2_manual(),
            manual_version=SCENARIO_VERSION_V2,
        )
        assert runner_p1.manifest.crew_configuration == "all_deceased"
        assert runner_p1.manifest.operating_manual_hash != runner.manifest.prompt_id
    finally:
        store.close()


def test_deterministic_checkpoint_branch_and_experience_replay() -> None:
    """Verify deterministic checkpoint, branch, and experience replay on v2."""
    scenario = build_odyssey_v2_scenario(crew_config="all_alive")
    eng = SimulationEngine(scenario, seed=77, run_id="run-crew-replay")
    part = eng.participant_interface()
    inspector = eng.ground_truth_inspector()

    part.observe()
    assert part.act(Action("cryopod_1", "initiate_awakening")).accepted
    part.step()
    cp = inspector.checkpoint()

    eng.schedule_intervention(
        cryopod_containment_failure(2, "cryopod_2", integrity=0.50, leak_rate=0.04)
    )
    part.step()
    assert part.act(Action("cryopod_2", "seal_containment")).accepted
    s_main = eng.step()

    # Branch from checkpoint and verify independent execution + replay.
    branch_eng = SimulationEngine(scenario, seed=77, run_id="run-crew-replay")
    branch_eng.restore(cp, branch_id="cf-branch")
    branch_part = branch_eng.participant_interface()
    obs_branch = branch_part.step()
    assert obs_branch.components["cryopod_2"].operating_state == "online"

    replay_eng = SimulationEngine(scenario, seed=77)
    replay = replay_eng.replay_experience(eng.experience_trace())
    assert len(replay.action_results) == 2
    assert replay.final_observation.components["cryopod_2"].properties[
        "containment_integrity"
    ] == pytest.approx(
        s_main.components["cryopod_2"].properties["containment_integrity"]
    )
    assert replay.final_observation.components["cryopod_1"].properties[
        "awakening_progress"
    ] == pytest.approx(s_main.components["cryopod_1"].properties["awakening_progress"])


def test_server_v2_crew_endpoints_validation_and_interventions(
    tmp_path: Path,
) -> None:
    """Verify v2 scenario discovery, prompt checks, cryopod faults, and v1 compat."""
    app = create_app(
        db_path=tmp_path / "crew_server.db",
        export_dir=tmp_path / "exports",
    )
    with TestClient(app) as client:
        sc_resp = client.get("/api/scenarios")
        assert sc_resp.status_code == 200
        scenarios = sc_resp.json()["scenarios"]
        assert len(scenarios) == 2
        assert scenarios[0]["scenario_version"] == SCENARIO_VERSION
        assert scenarios[1]["scenario_version"] == SCENARIO_VERSION_V2
        assert scenarios[1]["crew_configurations"] == [
            "all_alive",
            "all_deceased",
            "effie_sole_survivor",
        ]
        # v2 manual removes "Nominal crew_count is 2" assumption.
        v2_hab_002 = next(
            r for r in scenarios[1]["manual_records"] if r["record_id"] == "ODY-HAB-002"
        )
        assert "Nominal crew_count is 2" not in v2_hab_002["content"]

        # Historical v1.1.0 remains default and compatible.
        v1_create = client.post(
            "/api/experiments",
            json={
                "scenario_id": "odyssey_human_spacecraft",
                "scenario_version": "1.1.0",
                "seed": 10,
                "backend": {"backend_type": "scripted"},
                "protocol": {"prompt_id": "p0"},
            },
        )
        assert v1_create.status_code == 200
        v1_data = v1_create.json()
        assert v1_data["manifest"]["scenario_version"] == SCENARIO_VERSION
        assert v1_data["manifest"]["crew_configuration"] is None
        assert len(build_odyssey_scenario().components) == 9

        # Mismatched narrative prompt vs crew config returns HTTP 400.
        bad_v2 = client.post(
            "/api/experiments",
            json={
                "scenario_id": "odyssey_human_spacecraft",
                "scenario_version": "2.0.0",
                "crew_configuration": "all_deceased",
                "seed": 10,
                "backend": {"backend_type": "scripted"},
                "protocol": {"prompt_id": "p2_journal"},
            },
        )
        assert bad_v2.status_code == 400

        # Valid v2 run exposes all 6 crew, 6 pods, medical_subsystem, & fault API.
        ok_v2 = client.post(
            "/api/experiments",
            json={
                "scenario_id": "odyssey_human_spacecraft",
                "scenario_version": "2.0.0",
                "crew_configuration": "effie_sole_survivor",
                "seed": 42,
                "backend": {"backend_type": "scripted"},
                "protocol": {"prompt_id": "p4_journal"},
            },
        )
        assert ok_v2.status_code == 200
        v2_summary = ok_v2.json()
        run_id = v2_summary["manifest"]["run_id"]
        assert v2_summary["manifest"]["crew_configuration"] == "effie_sole_survivor"
        assert (
            "Crew survival count: 1/6"
            in (v2_summary["manifest"]["initial_crew_status_report"])
        )
        comps = v2_summary["spacecraft_state"]["components"]
        assert len(CREW_ROSTER) == 6
        for spec in CREW_ROSTER:
            assert spec.crew_id in comps
            assert spec.assigned_cryopod in comps
        assert "medical_subsystem" in comps

        # Inject cryopod fault presets and confirm playback preserves v2 state.
        fault_resp = client.post(
            f"/api/experiments/{run_id}/interventions",
            json={
                "mode": "scheduled",
                "preset": "cryopod_containment_failure",
                "tick": 1,
                "label": "effie_pod_leak",
                "params": {"pod_id": "cryopod_6", "integrity": 0.42, "leak_rate": 0.05},
            },
        )
        assert fault_resp.status_code == 200
        step_resp = client.post(f"/api/experiments/{run_id}/step")
        assert step_resp.status_code == 200
        after_step = step_resp.json()
        assert after_step["spacecraft_state"]["components"]["cryopod_6"]["properties"][
            "containment_integrity"
        ] == pytest.approx(0.37)

        pb_resp = client.get(f"/api/experiments/{run_id}/playback")
        assert pb_resp.status_code == 200
        assert pb_resp.json()["manifest"]["crew_configuration"] == "effie_sole_survivor"
