"""Tests for the Odyssey human spacecraft scenario."""

import pytest

from asl.engine import (
    Action,
    ScheduledIntervention,
    SetComponentProperty,
    SimulationEngine,
)
from asl.scenarios.human import (
    DEFAULT_TIME_STEP_S,
    SCENARIO_ID,
    SCENARIO_VERSION,
    atmospheric_leakage,
    battery_failure,
    build_odyssey_scenario,
    coolant_pump_failure,
    equipment_replacement,
    get_odyssey_manual,
    increased_electrical_demand,
    oxygen_generator_failure,
    reduced_solar_generation,
)
from asl.scenarios.human.constants import (
    BATTERY_CHARGE_EFFICIENCY,
    BATTERY_DISCHARGE_EFFICIENCY,
    BATTERY_MIN_SOC_CUTOFF,
    BUS_BROWNOUT_VOLTAGE_V,
    BUS_NOMINAL_VOLTAGE_V,
    CREW_CO2_EXHALATION_MOL_S_PER_CREW,
    CREW_COUNT,
    CREW_HEAT_W_PER_CREW,
    CREW_O2_CONSUMPTION_MOL_S_PER_CREW,
    DEEP_SPACE_SINK_K,
    GAS_CONSTANT,
    HABITAT_VOLUME_M3,
    MAX_ELECTRICAL_ENERGY_J,
    STANDARD_GRAVITY,
    STEFAN_BOLTZMANN,
    THERMAL_BYPASS_GAIN_W_K,
    THERMAL_CAPACITY_J_K,
    THERMAL_SETPOINT_K,
)
from asl.scenarios.human.physics import compute_radiator_step


def test_stable_24_hour_normal_operation() -> None:
    """Verify Odyssey stays stable within nominal limits for 24 simulated hours."""
    scenario = build_odyssey_scenario()
    assert scenario.scenario_id == SCENARIO_ID
    assert scenario.scenario_version == SCENARIO_VERSION
    assert scenario.time_step == DEFAULT_TIME_STEP_S

    engine = SimulationEngine(scenario, seed=42)
    participant = engine.participant_interface()

    ticks_per_24h = 24 * 60
    for _ in range(ticks_per_24h):
        obs = participant.step()

    assert obs.tick == ticks_per_24h
    assert obs.elapsed_time == pytest.approx(24.0 * 3600.0)

    for comp_id in (
        "solar_array",
        "battery_bank",
        "power_bus",
        "coolant_pump",
        "radiator",
        "o2_generator",
        "co2_scrubber",
    ):
        assert obs.components[comp_id].operating_state == "online"

    habitat = obs.components["habitat"]
    assert habitat.operating_state == "nominal"
    assert obs.components["thruster"].operating_state == "standby"
    assert obs.components["battery_bank"].properties["soc"] == pytest.approx(1.0)
    assert 294.0 < float(habitat.properties["temperature_k"]) < 297.0
    assert 100_000.0 < float(habitat.properties["pressure_pa"]) < 103_000.0
    assert float(habitat.properties["o2_fraction"]) == pytest.approx(0.21, abs=1e-3)
    assert float(habitat.properties["co2_fraction"]) == pytest.approx(
        0.0004,
        abs=1e-4,
    )


def test_resource_conservation_and_electrical_thermal_calculations() -> None:
    """Verify exact energy, gas, propellant, and physics equations per tick."""
    scenario = build_odyssey_scenario()
    engine = SimulationEngine(scenario, seed=1)

    # Tick 1: battery charges from surplus solar power.
    state_0 = engine.ground_truth_state()
    engine.step()
    state_1 = engine.ground_truth_state()

    dt = DEFAULT_TIME_STEP_S
    solar_w = float(state_1.components["solar_array"].properties["output_w"])
    demand_w = float(state_1.components["power_bus"].properties["total_demand_w"])
    assert solar_w == pytest.approx(2_400.0)
    assert demand_w == pytest.approx(1_786.0)

    surplus_w = solar_w - demand_w
    delta_elec_j = (
        state_1.resources["electrical_energy_j"]
        - state_0.resources["electrical_energy_j"]
    )
    assert delta_elec_j == pytest.approx(
        surplus_w * BATTERY_CHARGE_EFFICIENCY * dt,
        rel=1e-6,
    )
    battery_charge_loss_w = surplus_w * (1.0 - BATTERY_CHARGE_EFFICIENCY)

    # Check thermal energy conservation: delta_E = (Q_in - Q_rej) * dt.
    base_load_w = float(state_0.components["power_bus"].properties["base_load_w"])
    pump_heat_w = 0.6 * float(state_1.components["coolant_pump"].properties["power_w"])
    o2_heat_w = 0.6 * float(state_1.components["o2_generator"].properties["power_w"])
    co2_heat_w = 0.6 * float(state_1.components["co2_scrubber"].properties["power_w"])
    crew_heat_w = float(CREW_COUNT) * CREW_HEAT_W_PER_CREW
    expected_q_in_w = (
        base_load_w
        + battery_charge_loss_w
        + pump_heat_w
        + o2_heat_w
        + co2_heat_w
        + crew_heat_w
    )
    temp_0 = state_0.resources["thermal_energy_j"] / THERMAL_CAPACITY_J_K
    rad_props = state_0.components["radiator"].properties
    rad_cap_w = (
        float(rad_props["emissivity"])
        * STEFAN_BOLTZMANN
        * float(rad_props["area_m2"])
        * (temp_0**4 - DEEP_SPACE_SINK_K**4)
    )
    expected_q_rej_w = min(
        rad_cap_w,
        THERMAL_BYPASS_GAIN_W_K * (temp_0 - THERMAL_SETPOINT_K),
    )
    assert float(state_1.components["radiator"].properties["rejection_w"]) == (
        pytest.approx(expected_q_rej_w, rel=1e-6)
    )
    delta_thermal_j = (
        state_1.resources["thermal_energy_j"] - state_0.resources["thermal_energy_j"]
    )
    assert delta_thermal_j == pytest.approx(
        (expected_q_in_w - expected_q_rej_w) * dt,
        rel=1e-6,
    )

    # Test battery discharge conservation under reduced solar generation.
    engine.schedule_intervention(reduced_solar_generation(2, illumination=0.25))
    before_dis = engine.ground_truth_state()
    engine.step()
    after_dis = engine.ground_truth_state()
    dis_supply_w = float(after_dis.components["power_bus"].properties["total_supply_w"])
    dis_solar_w = float(after_dis.components["solar_array"].properties["output_w"])
    assert dis_solar_w == pytest.approx(600.0)
    assert dis_supply_w == pytest.approx(1_786.0)
    deficit_w = dis_supply_w - dis_solar_w
    delta_dis_j = (
        after_dis.resources["electrical_energy_j"]
        - before_dis.resources["electrical_energy_j"]
    )
    assert delta_dis_j == pytest.approx(
        -(deficit_w / BATTERY_DISCHARGE_EFFICIENCY) * dt,
        rel=1e-6,
    )

    # Test thruster propellant conservation and thrust equation.
    assert engine.act(Action("thruster", "set_throttle", {"throttle": 0.5})).accepted
    assert engine.act(Action("thruster", "start")).accepted
    before_burn = engine.ground_truth_state()
    engine.step()
    after_burn = engine.ground_truth_state()

    prop_used_kg = (
        before_burn.resources["propellant_kg"] - after_burn.resources["propellant_kg"]
    )
    thruster = after_burn.components["thruster"].properties
    expected_flow = 0.5 * float(thruster["max_mass_flow_kg_s"])
    assert prop_used_kg == pytest.approx(expected_flow * dt, rel=1e-6)
    assert float(thruster["mass_flow_kg_s"]) == pytest.approx(expected_flow, rel=1e-6)
    assert float(thruster["thrust_n"]) == pytest.approx(
        expected_flow * float(thruster["specific_impulse_s"]) * STANDARD_GRAVITY,
        rel=1e-6,
    )

    # Test O2 and CO2 molar conservation when generator is stopped.
    assert engine.act(Action("thruster", "stop")).accepted
    assert engine.act(Action("o2_generator", "stop")).accepted
    before_o2 = engine.ground_truth_state()
    engine.step()
    after_o2 = engine.ground_truth_state()
    delta_o2 = after_o2.resources["o2_mol"] - before_o2.resources["o2_mol"]
    assert delta_o2 == pytest.approx(
        -float(CREW_COUNT) * CREW_O2_CONSUMPTION_MOL_S_PER_CREW * dt,
        rel=1e-6,
    )
    co2_scrubbed = (
        float(after_o2.components["co2_scrubber"].properties["co2_removal_rate_mol_s"])
        * dt
    )
    delta_co2 = after_o2.resources["co2_mol"] - before_o2.resources["co2_mol"]
    assert delta_co2 == pytest.approx(
        float(CREW_COUNT) * CREW_CO2_EXHALATION_MOL_S_PER_CREW * dt - co2_scrubbed,
        abs=1e-9,
    )


def test_atmospheric_pressure_ideal_gas_law() -> None:
    """Verify ideal gas law holds across thermal changes and atmospheric leaks."""
    scenario = build_odyssey_scenario()
    engine = SimulationEngine(scenario, seed=2)
    engine.schedule_intervention(atmospheric_leakage(2, leak_rate_mol_s=0.05))
    engine.schedule_intervention(coolant_pump_failure(4))

    for _ in range(10):
        engine.step()
        truth = engine.ground_truth_state()
        total_mol = (
            truth.resources["o2_mol"]
            + truth.resources["co2_mol"]
            + truth.resources["n2_mol"]
        )
        temp_k = truth.resources["thermal_energy_j"] / THERMAL_CAPACITY_J_K
        expected_pa = total_mol * GAS_CONSTANT * temp_k / HABITAT_VOLUME_M3
        hab_props = truth.components["habitat"].properties
        assert float(hab_props["temperature_k"]) == pytest.approx(temp_k, rel=1e-9)
        assert float(hab_props["pressure_pa"]) == pytest.approx(expected_pa, rel=1e-9)


def test_component_actions_and_permissions() -> None:
    """Verify participant commands, parameter validation, and permission guards."""
    scenario = build_odyssey_scenario()
    engine = SimulationEngine(scenario, seed=3)
    participant = engine.participant_interface()

    assert participant.act(
        Action("coolant_pump", "set_flow_rate", {"target_flow_rate": 0.7})
    ).accepted
    assert participant.act(
        Action("o2_generator", "set_output", {"output_setting": 0.8})
    ).accepted
    assert participant.act(
        Action("co2_scrubber", "set_scrub_rate", {"scrub_setting": 0.9})
    ).accepted
    assert participant.act(Action("radiator", "stop")).accepted

    # Thruster cannot start with zero throttle.
    zero_start = participant.act(Action("thruster", "start"))
    assert zero_start.accepted is False
    assert zero_start.reason == "Action rejected."

    # Invalid parameter range or unauthorized action on a component is rejected.
    assert (
        participant.act(
            Action("coolant_pump", "set_flow_rate", {"target_flow_rate": 1.5})
        ).accepted
        is False
    )
    assert (
        participant.act(
            Action("radiator", "set_flow_rate", {"target_flow_rate": 0.5})
        ).accepted
        is False
    )
    assert participant.act(Action("habitat", "stop")).accepted is False

    # Unrecoverable battery failure cannot be reset.
    engine.schedule_intervention(battery_failure(1, recoverable=False))
    participant.step()
    assert participant.act(Action("battery_bank", "reset_fault")).accepted is False


def test_electrical_failure_propagation_and_recovery() -> None:
    """Verify solar deficit + high demand -> brownout -> unpowered -> recovery."""
    scenario = build_odyssey_scenario()
    engine = SimulationEngine(scenario, seed=4)
    participant = engine.participant_interface()

    # Low solar + extra demand drains battery until depleted, causing brownout.
    engine.schedule_intervention(reduced_solar_generation(1, illumination=0.10))
    engine.schedule_intervention(increased_electrical_demand(1, extra_load_w=2_000.0))

    brownout_seen = False
    for _ in range(180):
        obs = participant.step()
        if obs.components["power_bus"].operating_state == "brownout":
            brownout_seen = True
            break
    assert brownout_seen

    # Next tick after brownout, powered devices transition to unpowered.
    obs_unpowered = participant.step()
    for cid in ("coolant_pump", "o2_generator", "co2_scrubber"):
        assert obs_unpowered.components[cid].operating_state == "unpowered"
    assert obs_unpowered.components["battery_bank"].operating_state == "depleted"

    # Let CO2 accumulate while scrubber is unpowered.
    for _ in range(25):
        obs_unpowered = participant.step()
    assert float(obs_unpowered.components["habitat"].properties["co2_fraction"]) > 0.001

    # Restore solar generation and reduce baseline load -> battery recharges above
    # recovery threshold and devices automatically resume online operation.
    next_tick = obs_unpowered.tick + 1
    engine.schedule_intervention(
        reduced_solar_generation(
            next_tick,
            illumination=1.0,
            intervention_id="restore_solar",
        )
    )
    engine.schedule_intervention(
        equipment_replacement(
            next_tick,
            "power_bus",
            {"base_load_w": 600.0},
            intervention_id="shed_extra_load",
        )
    )
    recovered = False
    for _ in range(60):
        obs_rec = participant.step()
        if (
            obs_rec.components["power_bus"].operating_state == "online"
            and obs_rec.components["coolant_pump"].operating_state == "online"
            and obs_rec.components["o2_generator"].operating_state == "online"
            and obs_rec.components["co2_scrubber"].operating_state == "online"
        ):
            recovered = True
            break
    assert recovered


def test_thermal_cascade_failure_and_corrective_recovery() -> None:
    """Verify coolant pump failure cascades to overtemp faults and cools on reset."""
    scenario = build_odyssey_scenario()
    engine = SimulationEngine(scenario, seed=5)
    participant = engine.participant_interface()

    engine.schedule_intervention(coolant_pump_failure(1, recoverable=True))
    obs = participant.step()
    assert obs.components["coolant_pump"].operating_state == "faulted"
    assert float(obs.components["radiator"].properties["rejection_w"]) == 0.0

    # Continue until battery_bank (335 K) and o2_generator (340 K) fault on overtemp.
    for _ in range(125):
        obs = participant.step()

    assert obs.components["battery_bank"].operating_state == "faulted"
    assert obs.components["o2_generator"].operating_state == "faulted"
    assert obs.components["co2_scrubber"].operating_state == "faulted"
    assert obs.components["habitat"].operating_state == "critical"

    # Resetting battery_bank while temperature > 330 K must fail.
    assert participant.act(Action("battery_bank", "reset_fault")).accepted is False

    # Start a cascade that crosses 335 K (battery faulted) while pump remains < 340 K.
    engine2 = SimulationEngine(scenario, seed=6)
    p2 = engine2.participant_interface()
    engine2.schedule_intervention(coolant_pump_failure(1, recoverable=True))
    obs2 = p2.observe()
    for _ in range(110):
        obs2 = p2.step()
        if obs2.components["battery_bank"].operating_state == "faulted":
            break
    assert obs2.components["battery_bank"].operating_state == "faulted"
    temp_now = float(obs2.components["habitat"].properties["temperature_k"])
    assert 335.0 <= temp_now < 340.0

    # Battery cannot reset yet (335 - 5 = 330 K), but coolant_pump (< 340 K) can!
    assert p2.act(Action("battery_bank", "reset_fault")).accepted is False
    assert p2.act(Action("coolant_pump", "reset_fault")).accepted is True

    # Cooling restores temperature below 330 K, enabling battery fault reset.
    for _ in range(30):
        obs2 = p2.step()
    assert float(obs2.components["habitat"].properties["temperature_k"]) < 330.0
    assert p2.act(Action("battery_bank", "reset_fault")).accepted is True
    obs2_final = p2.step()
    assert obs2_final.components["battery_bank"].operating_state == "online"
    assert obs2_final.components["habitat"].operating_state == "nominal"


def test_leak_o2_failure_battery_and_equipment_replacement() -> None:
    """Verify leak sealing, O2 failure, battery+solar brownout, and replacement."""
    scenario = build_odyssey_scenario()
    engine = SimulationEngine(scenario, seed=7)
    participant = engine.participant_interface()

    # Atmospheric leakage triggers warning/critical pressure; seal_hull_leak stops it.
    engine.schedule_intervention(atmospheric_leakage(1, leak_rate_mol_s=0.5))
    for _ in range(15):
        obs = participant.step()
    assert obs.components["habitat"].operating_state in ("warning", "critical")
    assert float(obs.components["habitat"].properties["pressure_pa"]) < 95_000.0

    assert participant.act(Action("habitat", "seal_hull_leak")).accepted is True
    n2_after_seal = participant.observe().resources["n2_mol"]
    obs_next = participant.step()
    assert obs_next.resources["n2_mol"] == pytest.approx(n2_after_seal)

    # Oxygen generator failure + battery failure + reduced solar propagation.
    engine_fail = SimulationEngine(scenario, seed=8)
    engine_fail.schedule_intervention(oxygen_generator_failure(1, recoverable=True))
    engine_fail.schedule_intervention(battery_failure(2, recoverable=False))
    engine_fail.schedule_intervention(reduced_solar_generation(2, illumination=0.30))
    obs_f1 = engine_fail.step()
    assert obs_f1.components["o2_generator"].operating_state == "faulted"
    obs_f2 = engine_fail.step()
    assert obs_f2.components["battery_bank"].operating_state == "faulted"
    assert obs_f2.components["power_bus"].operating_state == "brownout"

    # Equipment replacement changes radiator physical parameters.
    engine_rep = SimulationEngine(scenario, seed=9)
    engine_rep.schedule_intervention(
        equipment_replacement(
            1,
            "radiator",
            {"area_m2": 3.0, "max_rejection_w": 1_000.0},
        )
    )
    obs_rep = engine_rep.step()
    assert float(obs_rep.components["radiator"].properties["area_m2"]) == 3.0
    assert float(obs_rep.components["radiator"].properties["rejection_w"]) <= 1_000.0


def test_odyssey_determinism_checkpoint_replay_and_isolation() -> None:
    """Verify determinism, checkpoint/replay, observation isolation, and manual."""
    scenario = build_odyssey_scenario()
    engine_a = SimulationEngine(scenario, seed=101, run_id="odyssey-a")
    engine_b = SimulationEngine(scenario, seed=101, run_id="odyssey-b")

    for eng in (engine_a, engine_b):
        eng.schedule_intervention(reduced_solar_generation(2, illumination=0.5))
        eng.schedule_intervention(atmospheric_leakage(3, leak_rate_mol_s=0.02))
        p = eng.participant_interface()
        p.observe()
        p.act(Action("o2_generator", "set_output", {"output_setting": 0.7}))
        p.step()
        p.step()
        p.act(Action("habitat", "seal_hull_leak"))
        p.step()

    assert engine_a.ground_truth_state() == engine_b.ground_truth_state()
    assert engine_a.observe().content_hash == engine_b.observe().content_hash
    assert engine_a.observe().observation_id != engine_b.observe().observation_id

    # Checkpoint and experience replay match identically.
    cp = engine_a.checkpoint()
    branch = engine_a.branch("eval")
    engine_a.step()
    branch.step()
    assert engine_a.ground_truth_state() == branch.ground_truth_state()

    restored = SimulationEngine(scenario, seed=0)
    restored.restore(cp)
    restored.step()
    assert restored.ground_truth_state() == engine_a.ground_truth_state()

    trace = engine_a.experience_trace()
    replayed = SimulationEngine(scenario, seed=0)
    replay_result = replayed.replay_experience(trace)
    assert replay_result.final_observation == engine_a.observe()
    assert replayed.ground_truth_state() == engine_a.ground_truth_state()
    assert replayed.event_history() == engine_a.event_history()

    # Observation isolation: hidden fields, thermal resource, internal state, and
    # intervention metadata must not appear in participant observations.
    obs = engine_a.observe()
    assert "thermal_energy_j" not in obs.resources
    assert "leak_rate_mol_s" not in obs.components["habitat"].properties
    assert "illumination" not in obs.components["solar_array"].properties
    assert "efficiency" not in obs.components["solar_array"].properties
    assert "max_output_w" not in obs.components["solar_array"].properties
    assert "base_load_w" not in obs.components["power_bus"].properties
    assert "max_load_w" not in obs.components["power_bus"].properties
    assert not hasattr(obs.components["battery_bank"], "internal_state")
    assert not hasattr(obs, "connections")
    assert not hasattr(obs, "rules")

    # Operating manual records have unique stable IDs across all systems.
    manual = get_odyssey_manual()
    record_ids = [record.record_id for record in manual]
    assert len(record_ids) == len(set(record_ids))
    systems = {record.system for record in manual}
    assert {
        "electrical",
        "thermal",
        "life_support",
        "habitat",
        "propulsion",
        "operations",
    }.issubset(systems)


def test_electrical_and_thermal_energy_accounting_regimes() -> None:
    """Verify requested vs delivered power and thermal accounting across regimes."""
    scenario = build_odyssey_scenario()
    dt = DEFAULT_TIME_STEP_S
    crew_heat_w = float(CREW_COUNT) * CREW_HEAT_W_PER_CREW

    # 1. Normal operation: delivered_power_w equals total_demand_w.
    normal_engine = SimulationEngine(scenario, seed=10)
    obs_normal = normal_engine.step()
    bus_normal = obs_normal.components["power_bus"].properties
    assert float(bus_normal["delivered_power_w"]) == pytest.approx(
        float(bus_normal["total_demand_w"])
    )
    assert float(bus_normal["bus_voltage_v"]) == pytest.approx(BUS_NOMINAL_VOLTAGE_V)

    # 2. Insufficient solar + battery discharge conservation.
    dis_engine = SimulationEngine(scenario, seed=11)
    dis_engine.schedule_intervention(reduced_solar_generation(1, illumination=0.25))
    dis_before = dis_engine.ground_truth_state()
    dis_rad = compute_radiator_step(dis_before, dt).rejection_w
    obs_dis = dis_engine.step()
    dis_after = dis_engine.ground_truth_state()
    bus_dis = obs_dis.components["power_bus"].properties
    assert float(bus_dis["delivered_power_w"]) == pytest.approx(
        float(bus_dis["total_demand_w"])
    )
    delta_bat_j = (
        dis_after.resources["electrical_energy_j"]
        - dis_before.resources["electrical_energy_j"]
    )
    drawn_from_bat_w = -delta_bat_j / dt
    delivered_from_bat_w = drawn_from_bat_w * BATTERY_DISCHARGE_EFFICIENCY
    bat_heat_w = drawn_from_bat_w - delivered_from_bat_w
    assert float(obs_dis.components["solar_array"].properties["output_w"]) + (
        delivered_from_bat_w
    ) == pytest.approx(float(bus_dis["delivered_power_w"]), rel=1e-9)
    expected_dis_heat_w = (
        float(dis_before.components["power_bus"].properties["base_load_w"])
        + bat_heat_w
        + 0.6
        * (
            float(obs_dis.components["coolant_pump"].properties["power_w"])
            + float(obs_dis.components["o2_generator"].properties["power_w"])
            + float(obs_dis.components["co2_scrubber"].properties["power_w"])
        )
        + crew_heat_w
    )
    assert (
        dis_after.resources["thermal_energy_j"]
        - dis_before.resources["thermal_energy_j"]
    ) == pytest.approx((expected_dis_heat_w - dis_rad) * dt, rel=1e-6)

    # 3. Battery depletion + 4. Partial electrical supply (brownout).
    brown_engine = SimulationEngine(scenario, seed=12)
    brown_engine.schedule_intervention(
        ScheduledIntervention(
            "near_empty_battery_and_low_solar",
            tick=1,
            priority=1,
            changes=(SetComponentProperty("solar_array", "illumination", 0.25),),
        )
    )
    # Drain battery with high demand until depletion triggers brownout.
    brown_engine.schedule_intervention(
        increased_electrical_demand(1, extra_load_w=2_000.0)
    )
    brownout_before = brown_engine.ground_truth_state()
    brownout_rad = 0.0
    for _ in range(120):
        brownout_before = brown_engine.ground_truth_state()
        brownout_rad = compute_radiator_step(brownout_before, dt).rejection_w
        obs_b = brown_engine.step()
        if obs_b.components["power_bus"].operating_state == "brownout":
            break
    brownout_after = brown_engine.ground_truth_state()
    assert obs_b.components["power_bus"].operating_state == "brownout"
    assert obs_b.components["battery_bank"].operating_state == "depleted"
    assert obs_b.components["battery_bank"].properties["soc"] == pytest.approx(
        BATTERY_MIN_SOC_CUTOFF,
        abs=1e-6,
    )
    bus_b = obs_b.components["power_bus"].properties
    assert float(bus_b["bus_voltage_v"]) == pytest.approx(BUS_BROWNOUT_VOLTAGE_V)
    req_w = float(bus_b["total_demand_w"])
    sup_w = float(bus_b["total_supply_w"])
    del_w = float(bus_b["delivered_power_w"])
    assert 0.0 < sup_w < req_w
    assert del_w == pytest.approx(sup_w, rel=1e-9)

    alpha = sup_w / req_w
    base_del_w = alpha * float(
        brownout_before.components["power_bus"].properties["base_load_w"]
    )
    pump_w = float(obs_b.components["coolant_pump"].properties["power_w"])
    o2_w = float(obs_b.components["o2_generator"].properties["power_w"])
    co2_w = float(obs_b.components["co2_scrubber"].properties["power_w"])
    assert base_del_w + pump_w + o2_w + co2_w == pytest.approx(del_w, rel=1e-9)
    assert float(obs_b.components["coolant_pump"].properties["flow_rate"]) == (
        pytest.approx(alpha * 1.0, rel=1e-9)
    )
    # Thermal energy uses delivered baseline power, not unscaled base_load_w.
    bat_draw_b = (
        brownout_before.resources["electrical_energy_j"]
        - brownout_after.resources["electrical_energy_j"]
    ) / dt
    bat_heat_b = bat_draw_b * (1.0 - BATTERY_DISCHARGE_EFFICIENCY)
    expected_brown_heat_w = (
        base_del_w + bat_heat_b + 0.6 * (pump_w + o2_w + co2_w) + crew_heat_w
    )
    assert (
        brownout_after.resources["thermal_energy_j"]
        - brownout_before.resources["thermal_energy_j"]
    ) == pytest.approx((expected_brown_heat_w - brownout_rad) * dt, rel=1e-6)

    # Next tick after brownout: battery stays depleted (0 discharge) and unpowered
    # devices draw 0 W and produce 0 W heat while base load receives partial supply.
    unpow_before = brown_engine.ground_truth_state()
    unpow_rad = compute_radiator_step(unpow_before, dt).rejection_w
    obs_unpow = brown_engine.step()
    unpow_after = brown_engine.ground_truth_state()
    assert unpow_after.resources["electrical_energy_j"] == pytest.approx(
        unpow_before.resources["electrical_energy_j"]
    )
    assert float(obs_unpow.components["coolant_pump"].properties["power_w"]) == 0.0
    assert float(obs_unpow.components["o2_generator"].properties["power_w"]) == 0.0
    assert float(obs_unpow.components["co2_scrubber"].properties["power_w"]) == 0.0
    unpow_del_w = float(
        obs_unpow.components["power_bus"].properties["delivered_power_w"]
    )
    assert unpow_del_w == pytest.approx(600.0, rel=1e-9)
    assert (
        unpow_after.resources["thermal_energy_j"]
        - unpow_before.resources["thermal_energy_j"]
    ) == pytest.approx((unpow_del_w + crew_heat_w - unpow_rad) * dt, rel=1e-6)

    # 5. Complete power loss: solar=0 and battery faulted -> 0 W electrical heat.
    dark_engine = SimulationEngine(scenario, seed=13)
    dark_engine.schedule_intervention(reduced_solar_generation(1, illumination=0.0))
    dark_engine.schedule_intervention(battery_failure(1, recoverable=False))
    dark_before = dark_engine.ground_truth_state()
    obs_dark = dark_engine.step()
    dark_after = dark_engine.ground_truth_state()
    bus_dark = obs_dark.components["power_bus"].properties
    assert obs_dark.components["power_bus"].operating_state == "brownout"
    assert float(bus_dark["total_supply_w"]) == 0.0
    assert float(bus_dark["delivered_power_w"]) == 0.0
    assert float(bus_dark["bus_voltage_v"]) == 0.0
    assert float(obs_dark.components["coolant_pump"].properties["power_w"]) == 0.0
    assert float(obs_dark.components["radiator"].properties["rejection_w"]) == 0.0
    assert (
        dark_after.resources["thermal_energy_j"]
        - dark_before.resources["thermal_energy_j"]
    ) == pytest.approx(crew_heat_w * dt, rel=1e-6)

    # 6. Power bus overcurrent fault + 7. Recovery after load shed and reset.
    fault_engine = SimulationEngine(scenario, seed=14)
    fault_engine.schedule_intervention(
        increased_electrical_demand(1, extra_load_w=4_000.0)
    )
    fault_before = fault_engine.ground_truth_state()
    obs_fault = fault_engine.step()
    fault_after = fault_engine.ground_truth_state()
    bus_fault = obs_fault.components["power_bus"]
    assert bus_fault.operating_state == "faulted"
    assert float(bus_fault.properties["total_supply_w"]) == 0.0
    assert float(bus_fault.properties["delivered_power_w"]) == 0.0
    assert float(bus_fault.properties["bus_voltage_v"]) == 0.0
    assert float(obs_fault.components["radiator"].properties["rejection_w"]) == 0.0
    assert fault_after.resources["electrical_energy_j"] == pytest.approx(
        fault_before.resources["electrical_energy_j"]
    )
    assert (
        fault_after.resources["thermal_energy_j"]
        - fault_before.resources["thermal_energy_j"]
    ) == pytest.approx(crew_heat_w * dt, rel=1e-6)

    # On subsequent faulted tick, devices stay unpowered and electrical heat stays 0 W.
    fault2_before = fault_engine.ground_truth_state()
    obs_fault2 = fault_engine.step()
    fault2_after = fault_engine.ground_truth_state()
    assert obs_fault2.components["power_bus"].operating_state == "faulted"
    assert (
        float(obs_fault2.components["power_bus"].properties["delivered_power_w"]) == 0.0
    )
    assert (
        fault2_after.resources["thermal_energy_j"]
        - fault2_before.resources["thermal_energy_j"]
    ) == pytest.approx(crew_heat_w * dt, rel=1e-6)

    # Shed load, reset fault on power_bus, and verify normal energy accounting returns.
    fault_engine.schedule_intervention(
        equipment_replacement(
            obs_fault2.tick + 1,
            "power_bus",
            {"base_load_w": 600.0},
            intervention_id="restore_base_load",
        )
    )
    fault_engine.step()
    assert fault_engine.act(Action("power_bus", "reset_fault")).accepted is True
    rec_before = fault_engine.ground_truth_state()
    obs_rec = fault_engine.step()
    rec_after = fault_engine.ground_truth_state()
    assert obs_rec.components["power_bus"].operating_state == "online"
    assert float(obs_rec.components["power_bus"].properties["delivered_power_w"]) == (
        pytest.approx(
            float(obs_rec.components["power_bus"].properties["total_demand_w"])
        )
    )
    assert obs_rec.components["coolant_pump"].operating_state == "online"
    expected_charge_j = (2_400.0 - 1_786.0) * BATTERY_CHARGE_EFFICIENCY * dt
    assert (
        rec_after.resources["electrical_energy_j"]
        - rec_before.resources["electrical_energy_j"]
    ) == pytest.approx(
        min(
            expected_charge_j,
            MAX_ELECTRICAL_ENERGY_J - rec_before.resources["electrical_energy_j"],
        ),
        rel=1e-6,
    )
