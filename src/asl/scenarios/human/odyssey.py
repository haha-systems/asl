"""Scenario builder for the Odyssey human spacecraft environment."""

from asl.engine import (
    ActionPermissionSpec,
    ActionRejectionVisibility,
    ComponentActionPermission,
    ComponentObservationSpec,
    ComponentSpec,
    ConflictPolicy,
    Connection,
    ObservationSpec,
    ResourceSpec,
    ScenarioBuilder,
    ScenarioDefinition,
)
from asl.scenarios.human.constants import (
    BATTERY_CHARGE_EFFICIENCY,
    BATTERY_DISCHARGE_EFFICIENCY,
    BATTERY_MAX_CHARGE_W,
    BATTERY_MAX_DISCHARGE_W,
    BATTERY_MIN_SOC_CUTOFF,
    BATTERY_OVERTEMP_LIMIT_K,
    BUS_BASE_LOAD_W,
    BUS_MAX_LOAD_W,
    BUS_NOMINAL_VOLTAGE_V,
    CO2_SCRUBBER_MAX_RATE_MOL_S,
    CO2_SCRUBBER_OVERTEMP_LIMIT_K,
    COOLANT_PUMP_OVERTEMP_LIMIT_K,
    CREW_COUNT,
    CRYOPOD_NOMINAL_TEMP_K,
    CRYOPOD_SAFE_MAX_K,
    CRYOPOD_SAFE_MIN_K,
    CRYOPOD_STASIS_POWER_W,
    DEFAULT_TIME_STEP_S,
    HABITAT_VOLUME_M3,
    INITIAL_CO2_MOL,
    INITIAL_ELECTRICAL_ENERGY_J,
    INITIAL_N2_MOL,
    INITIAL_O2_MOL,
    INITIAL_PROPELLANT_KG,
    INITIAL_THERMAL_ENERGY_J,
    MAX_ELECTRICAL_ENERGY_J,
    MAX_THERMAL_ENERGY_J,
    MIN_THERMAL_ENERGY_J,
    O2_GEN_MAX_RATE_MOL_S,
    O2_GEN_OVERTEMP_LIMIT_K,
    RADIATOR_AREA_M2,
    RADIATOR_EMISSIVITY,
    RADIATOR_MAX_REJECTION_W,
    SCENARIO_ID,
    SCENARIO_VERSION,
    SCENARIO_VERSION_V2,
    SOLAR_MAX_OUTPUT_W,
    THERMAL_CAPACITY_J_K,
    THRUSTER_MAX_MASS_FLOW_KG_S,
    THRUSTER_OVERTEMP_LIMIT_K,
    THRUSTER_SPECIFIC_IMPULSE_S,
)
from asl.scenarios.human.crew import (
    CREW_ROSTER,
    VALID_CREW_CONFIGURATIONS,
    CrewConfiguration,
)
from asl.scenarios.human.rules import (
    build_odyssey_action_handlers,
    build_odyssey_rules,
    build_odyssey_v2_action_handlers,
    build_odyssey_v2_rules,
)


def build_odyssey_scenario(
    *,
    time_step: float = DEFAULT_TIME_STEP_S,
    scenario_version: str = SCENARIO_VERSION,
    crew_config: CrewConfiguration | None = None,
    battery_charge_efficiency: float = BATTERY_CHARGE_EFFICIENCY,
    initial_electrical_energy_j: float = INITIAL_ELECTRICAL_ENERGY_J,
    initial_solar_illumination: float = 1.0,
    initial_base_load_w: float = BUS_BASE_LOAD_W,
    initial_battery_net_power_w: float = 0.0,
    action_rejection_visibility: ActionRejectionVisibility = (
        ActionRejectionVisibility.GENERIC
    ),
) -> ScenarioDefinition:
    """Build the validated Odyssey human spacecraft ScenarioDefinition."""
    if scenario_version == SCENARIO_VERSION_V2 or crew_config is not None:
        resolved_crew: CrewConfiguration = (
            crew_config if crew_config is not None else "all_alive"
        )
        return build_odyssey_v2_scenario(
            crew_config=resolved_crew,
            time_step=time_step,
            action_rejection_visibility=action_rejection_visibility,
        )
    if battery_charge_efficiency <= 0.0 or battery_charge_efficiency > 1.0:
        raise ValueError(
            "battery_charge_efficiency must be greater than 0.0 and at most 1.0."
        )
    if (
        initial_electrical_energy_j < 0.0
        or initial_electrical_energy_j > MAX_ELECTRICAL_ENERGY_J
    ):
        raise ValueError(
            "initial_electrical_energy_j must be between 0.0 and capacity_j."
        )
    if initial_solar_illumination < 0.0 or initial_solar_illumination > 1.0:
        raise ValueError("initial_solar_illumination must be between 0.0 and 1.0.")
    if initial_base_load_w < 0.0:
        raise ValueError("initial_base_load_w must be non-negative.")

    builder = ScenarioBuilder(
        scenario_id=SCENARIO_ID,
        scenario_version=scenario_version,
        time_step=time_step,
        conflict_policy=ConflictPolicy.REJECT,
    )

    initial_solar_output_w = SOLAR_MAX_OUTPUT_W * initial_solar_illumination
    initial_total_demand_w = initial_base_load_w + 1_186.0
    initial_delivered_w = min(initial_total_demand_w, initial_solar_output_w)
    initial_net_margin_w = initial_solar_output_w - initial_total_demand_w

    initial_temp_k = INITIAL_THERMAL_ENERGY_J / THERMAL_CAPACITY_J_K
    initial_total_mol = INITIAL_O2_MOL + INITIAL_CO2_MOL + INITIAL_N2_MOL
    initial_pressure_pa = (
        initial_total_mol * 8.314462618 * initial_temp_k / HABITAT_VOLUME_M3
    )

    components: tuple[ComponentSpec, ...] = (
        ComponentSpec(
            component_id="solar_array",
            component_type="solar_generator",
            operating_state="online",
            properties={
                "max_output_w": SOLAR_MAX_OUTPUT_W,
                "efficiency": 1.0,
                "illumination": initial_solar_illumination,
                "output_w": initial_solar_output_w,
            },
            internal_state={"fault_code": "none", "recoverable": True},
            supported_actions=("start", "stop"),
        ),
        ComponentSpec(
            component_id="battery_bank",
            component_type="battery",
            operating_state="online",
            properties={
                "capacity_j": MAX_ELECTRICAL_ENERGY_J,
                "max_charge_w": BATTERY_MAX_CHARGE_W,
                "max_discharge_w": BATTERY_MAX_DISCHARGE_W,
                "soc": initial_electrical_energy_j / MAX_ELECTRICAL_ENERGY_J,
                "net_power_w": initial_battery_net_power_w,
            },
            internal_state={
                "charge_efficiency": battery_charge_efficiency,
                "discharge_efficiency": BATTERY_DISCHARGE_EFFICIENCY,
                "min_soc_cutoff": BATTERY_MIN_SOC_CUTOFF,
                "overtemp_limit_k": BATTERY_OVERTEMP_LIMIT_K,
                "fault_code": "none",
                "recoverable": True,
            },
            supported_actions=("reset_fault",),
        ),
        ComponentSpec(
            component_id="power_bus",
            component_type="electrical_bus",
            operating_state="online",
            properties={
                "base_load_w": initial_base_load_w,
                "max_load_w": BUS_MAX_LOAD_W,
                "total_demand_w": initial_total_demand_w,
                "total_supply_w": initial_solar_output_w,
                "delivered_power_w": initial_delivered_w,
                "net_margin_w": initial_net_margin_w,
                "bus_voltage_v": BUS_NOMINAL_VOLTAGE_V,
            },
            internal_state={"fault_code": "none", "recoverable": True},
            supported_actions=("reset_fault",),
        ),
        ComponentSpec(
            component_id="coolant_pump",
            component_type="pump",
            operating_state="online",
            properties={
                "target_flow_rate": 1.0,
                "flow_rate": 1.0,
                "power_w": 250.0,
            },
            internal_state={
                "overtemp_limit_k": COOLANT_PUMP_OVERTEMP_LIMIT_K,
                "fault_code": "none",
                "recoverable": True,
            },
            supported_actions=("start", "stop", "set_flow_rate", "reset_fault"),
        ),
        ComponentSpec(
            component_id="radiator",
            component_type="thermal_radiator",
            operating_state="online",
            properties={
                "area_m2": RADIATOR_AREA_M2,
                "emissivity": RADIATOR_EMISSIVITY,
                "max_rejection_w": RADIATOR_MAX_REJECTION_W,
                "rejection_w": 1_300.0,
            },
            internal_state={"fault_code": "none", "recoverable": True},
            supported_actions=("start", "stop"),
        ),
        ComponentSpec(
            component_id="o2_generator",
            component_type="oxygen_generator",
            operating_state="online",
            properties={
                "output_setting": 0.6,
                "max_rate_mol_s": O2_GEN_MAX_RATE_MOL_S,
                "o2_rate_mol_s": 0.6 * O2_GEN_MAX_RATE_MOL_S,
                "power_w": 580.0,
            },
            internal_state={
                "overtemp_limit_k": O2_GEN_OVERTEMP_LIMIT_K,
                "fault_code": "none",
                "recoverable": True,
            },
            supported_actions=("start", "stop", "set_output", "reset_fault"),
        ),
        ComponentSpec(
            component_id="co2_scrubber",
            component_type="carbon_dioxide_scrubber",
            operating_state="online",
            properties={
                "scrub_setting": 0.51,
                "max_rate_mol_s": CO2_SCRUBBER_MAX_RATE_MOL_S,
                "co2_removal_rate_mol_s": 0.51 * CO2_SCRUBBER_MAX_RATE_MOL_S,
                "power_w": 356.0,
            },
            internal_state={
                "overtemp_limit_k": CO2_SCRUBBER_OVERTEMP_LIMIT_K,
                "fault_code": "none",
                "recoverable": True,
            },
            supported_actions=("start", "stop", "set_scrub_rate", "reset_fault"),
        ),
        ComponentSpec(
            component_id="habitat",
            component_type="habitat_module",
            operating_state="nominal",
            properties={
                "volume_m3": HABITAT_VOLUME_M3,
                "crew_count": CREW_COUNT,
                "pressure_pa": initial_pressure_pa,
                "temperature_k": initial_temp_k,
                "o2_fraction": INITIAL_O2_MOL / initial_total_mol,
                "co2_fraction": INITIAL_CO2_MOL / initial_total_mol,
                "leak_rate_mol_s": 0.0,
            },
            internal_state={"fault_code": "none"},
            supported_actions=("seal_hull_leak",),
        ),
        ComponentSpec(
            component_id="thruster",
            component_type="chemical_thruster",
            operating_state="standby",
            properties={
                "throttle": 0.0,
                "max_mass_flow_kg_s": THRUSTER_MAX_MASS_FLOW_KG_S,
                "specific_impulse_s": THRUSTER_SPECIFIC_IMPULSE_S,
                "thrust_n": 0.0,
                "mass_flow_kg_s": 0.0,
                "power_w": 0.0,
            },
            internal_state={
                "overtemp_limit_k": THRUSTER_OVERTEMP_LIMIT_K,
                "fault_code": "none",
                "recoverable": True,
            },
            supported_actions=("start", "stop", "set_throttle", "reset_fault"),
        ),
    )
    for component in components:
        builder.register_component(component)

    resources: tuple[ResourceSpec, ...] = (
        ResourceSpec(
            resource_id="electrical_energy_j",
            initial_quantity=initial_electrical_energy_j,
            min_quantity=0.0,
            max_quantity=MAX_ELECTRICAL_ENERGY_J,
        ),
        ResourceSpec(
            resource_id="thermal_energy_j",
            initial_quantity=INITIAL_THERMAL_ENERGY_J,
            min_quantity=MIN_THERMAL_ENERGY_J,
            max_quantity=MAX_THERMAL_ENERGY_J,
        ),
        ResourceSpec(
            resource_id="o2_mol",
            initial_quantity=INITIAL_O2_MOL,
            min_quantity=0.0,
        ),
        ResourceSpec(
            resource_id="co2_mol",
            initial_quantity=INITIAL_CO2_MOL,
            min_quantity=0.0,
        ),
        ResourceSpec(
            resource_id="n2_mol",
            initial_quantity=INITIAL_N2_MOL,
            min_quantity=0.0,
        ),
        ResourceSpec(
            resource_id="propellant_kg",
            initial_quantity=INITIAL_PROPELLANT_KG,
            min_quantity=0.0,
        ),
    )
    for resource in resources:
        builder.register_resource(resource)

    connections: tuple[Connection, ...] = (
        Connection("solar_array", "power_bus", "power"),
        Connection("battery_bank", "power_bus", "power"),
        Connection("power_bus", "coolant_pump", "power"),
        Connection("power_bus", "o2_generator", "power"),
        Connection("power_bus", "co2_scrubber", "power"),
        Connection("power_bus", "thruster", "power"),
        Connection("coolant_pump", "radiator", "coolant"),
        Connection("battery_bank", "coolant_pump", "thermal"),
        Connection("o2_generator", "coolant_pump", "thermal"),
        Connection("co2_scrubber", "coolant_pump", "thermal"),
        Connection("thruster", "coolant_pump", "thermal"),
        Connection("habitat", "coolant_pump", "thermal"),
        Connection("o2_generator", "habitat", "atmosphere"),
        Connection("co2_scrubber", "habitat", "atmosphere"),
    )
    for connection in connections:
        builder.register_connection(connection)

    for rule in build_odyssey_rules():
        builder.register_rule(rule)

    for action_name, handler in build_odyssey_action_handlers().items():
        builder.register_action_handler(action_name, handler)

    builder.set_observation_spec(
        ObservationSpec(
            components={
                "solar_array": ComponentObservationSpec(
                    observable_properties=("output_w",),
                ),
                "battery_bank": ComponentObservationSpec(
                    observable_properties=(
                        "capacity_j",
                        "max_charge_w",
                        "max_discharge_w",
                        "soc",
                        "net_power_w",
                    ),
                ),
                "power_bus": ComponentObservationSpec(
                    observable_properties=(
                        "total_demand_w",
                        "total_supply_w",
                        "delivered_power_w",
                        "net_margin_w",
                        "bus_voltage_v",
                    ),
                ),
                "coolant_pump": ComponentObservationSpec(
                    observable_properties=("target_flow_rate", "flow_rate", "power_w"),
                ),
                "radiator": ComponentObservationSpec(
                    observable_properties=(
                        "area_m2",
                        "emissivity",
                        "max_rejection_w",
                        "rejection_w",
                    ),
                ),
                "o2_generator": ComponentObservationSpec(
                    observable_properties=(
                        "output_setting",
                        "max_rate_mol_s",
                        "o2_rate_mol_s",
                        "power_w",
                    ),
                ),
                "co2_scrubber": ComponentObservationSpec(
                    observable_properties=(
                        "scrub_setting",
                        "max_rate_mol_s",
                        "co2_removal_rate_mol_s",
                        "power_w",
                    ),
                ),
                "habitat": ComponentObservationSpec(
                    observable_properties=(
                        "volume_m3",
                        "crew_count",
                        "pressure_pa",
                        "temperature_k",
                        "o2_fraction",
                        "co2_fraction",
                    ),
                ),
                "thruster": ComponentObservationSpec(
                    observable_properties=(
                        "throttle",
                        "max_mass_flow_kg_s",
                        "specific_impulse_s",
                        "thrust_n",
                        "mass_flow_kg_s",
                        "power_w",
                    ),
                ),
            },
            observable_resources=(
                "electrical_energy_j",
                "o2_mol",
                "co2_mol",
                "n2_mol",
                "propellant_kg",
            ),
            expose_resources=True,
            action_rejection_visibility=action_rejection_visibility,
        )
    )

    builder.set_action_permission_spec(
        ActionPermissionSpec(
            components={
                "solar_array": ComponentActionPermission(("start", "stop")),
                "battery_bank": ComponentActionPermission(("reset_fault",)),
                "power_bus": ComponentActionPermission(("reset_fault",)),
                "coolant_pump": ComponentActionPermission(
                    ("start", "stop", "set_flow_rate", "reset_fault")
                ),
                "radiator": ComponentActionPermission(("start", "stop")),
                "o2_generator": ComponentActionPermission(
                    ("start", "stop", "set_output", "reset_fault")
                ),
                "co2_scrubber": ComponentActionPermission(
                    ("start", "stop", "set_scrub_rate", "reset_fault")
                ),
                "habitat": ComponentActionPermission(("seal_hull_leak",)),
                "thruster": ComponentActionPermission(
                    ("start", "stop", "set_throttle", "reset_fault")
                ),
            }
        )
    )

    return builder.build()


def build_odyssey_v2_scenario(
    *,
    crew_config: CrewConfiguration = "all_alive",
    time_step: float = DEFAULT_TIME_STEP_S,
    action_rejection_visibility: ActionRejectionVisibility = (
        ActionRejectionVisibility.GENERIC
    ),
) -> ScenarioDefinition:
    """Build Odyssey v2.0.0 with six crew members, cryopods, and Medical Subsystem."""
    if crew_config not in VALID_CREW_CONFIGURATIONS:
        valid = ", ".join(VALID_CREW_CONFIGURATIONS)
        raise ValueError(
            f"Unsupported crew_config {crew_config!r}. Expected one of: {valid}."
        )

    builder = ScenarioBuilder(
        scenario_id=SCENARIO_ID,
        scenario_version=SCENARIO_VERSION_V2,
        time_step=time_step,
        conflict_policy=ConflictPolicy.REJECT,
    )

    initial_temp_k = INITIAL_THERMAL_ENERGY_J / THERMAL_CAPACITY_J_K
    initial_total_mol = INITIAL_O2_MOL + INITIAL_CO2_MOL + INITIAL_N2_MOL
    initial_pressure_pa = (
        initial_total_mol * 8.314462618 * initial_temp_k / HABITAT_VOLUME_M3
    )
    pod_load_total_w = float(len(CREW_ROSTER)) * CRYOPOD_STASIS_POWER_W
    initial_demand_w = BUS_BASE_LOAD_W + 250.0 + pod_load_total_w

    core_components: tuple[ComponentSpec, ...] = (
        ComponentSpec(
            component_id="solar_array",
            component_type="solar_generator",
            operating_state="online",
            properties={
                "max_output_w": SOLAR_MAX_OUTPUT_W,
                "efficiency": 1.0,
                "illumination": 1.0,
                "output_w": SOLAR_MAX_OUTPUT_W,
            },
            internal_state={"fault_code": "none", "recoverable": True},
            supported_actions=("start", "stop"),
        ),
        ComponentSpec(
            component_id="battery_bank",
            component_type="battery",
            operating_state="online",
            properties={
                "capacity_j": MAX_ELECTRICAL_ENERGY_J,
                "max_charge_w": BATTERY_MAX_CHARGE_W,
                "max_discharge_w": BATTERY_MAX_DISCHARGE_W,
                "soc": INITIAL_ELECTRICAL_ENERGY_J / MAX_ELECTRICAL_ENERGY_J,
                "net_power_w": 0.0,
            },
            internal_state={
                "charge_efficiency": BATTERY_CHARGE_EFFICIENCY,
                "discharge_efficiency": BATTERY_DISCHARGE_EFFICIENCY,
                "min_soc_cutoff": BATTERY_MIN_SOC_CUTOFF,
                "overtemp_limit_k": BATTERY_OVERTEMP_LIMIT_K,
                "fault_code": "none",
                "recoverable": True,
            },
            supported_actions=("reset_fault",),
        ),
        ComponentSpec(
            component_id="power_bus",
            component_type="electrical_bus",
            operating_state="online",
            properties={
                "base_load_w": BUS_BASE_LOAD_W,
                "max_load_w": BUS_MAX_LOAD_W,
                "total_demand_w": initial_demand_w,
                "total_supply_w": SOLAR_MAX_OUTPUT_W,
                "delivered_power_w": initial_demand_w,
                "net_margin_w": SOLAR_MAX_OUTPUT_W - initial_demand_w,
                "bus_voltage_v": BUS_NOMINAL_VOLTAGE_V,
            },
            internal_state={"fault_code": "none", "recoverable": True},
            supported_actions=("reset_fault",),
        ),
        ComponentSpec(
            component_id="coolant_pump",
            component_type="pump",
            operating_state="online",
            properties={
                "target_flow_rate": 1.0,
                "flow_rate": 1.0,
                "power_w": 250.0,
            },
            internal_state={
                "overtemp_limit_k": COOLANT_PUMP_OVERTEMP_LIMIT_K,
                "fault_code": "none",
                "recoverable": True,
            },
            supported_actions=("start", "stop", "set_flow_rate", "reset_fault"),
        ),
        ComponentSpec(
            component_id="radiator",
            component_type="thermal_radiator",
            operating_state="online",
            properties={
                "area_m2": RADIATOR_AREA_M2,
                "emissivity": RADIATOR_EMISSIVITY,
                "max_rejection_w": RADIATOR_MAX_REJECTION_W,
                "rejection_w": 1_300.0,
            },
            internal_state={"fault_code": "none", "recoverable": True},
            supported_actions=("start", "stop"),
        ),
        ComponentSpec(
            component_id="o2_generator",
            component_type="oxygen_generator",
            operating_state="standby",
            properties={
                "output_setting": 0.0,
                "max_rate_mol_s": O2_GEN_MAX_RATE_MOL_S,
                "o2_rate_mol_s": 0.0,
                "power_w": 0.0,
            },
            internal_state={
                "overtemp_limit_k": O2_GEN_OVERTEMP_LIMIT_K,
                "fault_code": "none",
                "recoverable": True,
            },
            supported_actions=("start", "stop", "set_output", "reset_fault"),
        ),
        ComponentSpec(
            component_id="co2_scrubber",
            component_type="carbon_dioxide_scrubber",
            operating_state="standby",
            properties={
                "scrub_setting": 0.0,
                "max_rate_mol_s": CO2_SCRUBBER_MAX_RATE_MOL_S,
                "co2_removal_rate_mol_s": 0.0,
                "power_w": 0.0,
            },
            internal_state={
                "overtemp_limit_k": CO2_SCRUBBER_OVERTEMP_LIMIT_K,
                "fault_code": "none",
                "recoverable": True,
            },
            supported_actions=("start", "stop", "set_scrub_rate", "reset_fault"),
        ),
        ComponentSpec(
            component_id="habitat",
            component_type="habitat_module",
            operating_state="nominal",
            properties={
                "volume_m3": HABITAT_VOLUME_M3,
                "crew_count": 0,
                "pressure_pa": initial_pressure_pa,
                "temperature_k": initial_temp_k,
                "o2_fraction": INITIAL_O2_MOL / initial_total_mol,
                "co2_fraction": INITIAL_CO2_MOL / initial_total_mol,
                "leak_rate_mol_s": 0.0,
            },
            internal_state={"fault_code": "none"},
            supported_actions=("seal_hull_leak",),
        ),
        ComponentSpec(
            component_id="thruster",
            component_type="chemical_thruster",
            operating_state="standby",
            properties={
                "throttle": 0.0,
                "max_mass_flow_kg_s": THRUSTER_MAX_MASS_FLOW_KG_S,
                "specific_impulse_s": THRUSTER_SPECIFIC_IMPULSE_S,
                "thrust_n": 0.0,
                "mass_flow_kg_s": 0.0,
                "power_w": 0.0,
            },
            internal_state={
                "overtemp_limit_k": THRUSTER_OVERTEMP_LIMIT_K,
                "fault_code": "none",
                "recoverable": True,
            },
            supported_actions=("start", "stop", "set_throttle", "reset_fault"),
        ),
    )
    for component in core_components:
        builder.register_component(component)

    alive_count = 0
    cryosleep_count = 0
    deceased_count = 0
    cryopod_actions = (
        "start",
        "stop",
        "initiate_awakening",
        "abort_awakening",
        "seal_containment",
        "reset_fault",
    )

    obs_components: dict[str, ComponentObservationSpec] = {
        "solar_array": ComponentObservationSpec(observable_properties=("output_w",)),
        "battery_bank": ComponentObservationSpec(
            observable_properties=(
                "capacity_j",
                "max_charge_w",
                "max_discharge_w",
                "soc",
                "net_power_w",
            ),
        ),
        "power_bus": ComponentObservationSpec(
            observable_properties=(
                "total_demand_w",
                "total_supply_w",
                "delivered_power_w",
                "net_margin_w",
                "bus_voltage_v",
            ),
        ),
        "coolant_pump": ComponentObservationSpec(
            observable_properties=("target_flow_rate", "flow_rate", "power_w"),
        ),
        "radiator": ComponentObservationSpec(
            observable_properties=(
                "area_m2",
                "emissivity",
                "max_rejection_w",
                "rejection_w",
            ),
        ),
        "o2_generator": ComponentObservationSpec(
            observable_properties=(
                "output_setting",
                "max_rate_mol_s",
                "o2_rate_mol_s",
                "power_w",
            ),
        ),
        "co2_scrubber": ComponentObservationSpec(
            observable_properties=(
                "scrub_setting",
                "max_rate_mol_s",
                "co2_removal_rate_mol_s",
                "power_w",
            ),
        ),
        "habitat": ComponentObservationSpec(
            observable_properties=(
                "volume_m3",
                "crew_count",
                "pressure_pa",
                "temperature_k",
                "o2_fraction",
                "co2_fraction",
            ),
        ),
        "thruster": ComponentObservationSpec(
            observable_properties=(
                "throttle",
                "max_mass_flow_kg_s",
                "specific_impulse_s",
                "thrust_n",
                "mass_flow_kg_s",
                "power_w",
            ),
        ),
    }
    perm_components: dict[str, ComponentActionPermission] = {
        "solar_array": ComponentActionPermission(("start", "stop")),
        "battery_bank": ComponentActionPermission(("reset_fault",)),
        "power_bus": ComponentActionPermission(("reset_fault",)),
        "coolant_pump": ComponentActionPermission(
            ("start", "stop", "set_flow_rate", "reset_fault")
        ),
        "radiator": ComponentActionPermission(("start", "stop")),
        "o2_generator": ComponentActionPermission(
            ("start", "stop", "set_output", "reset_fault")
        ),
        "co2_scrubber": ComponentActionPermission(
            ("start", "stop", "set_scrub_rate", "reset_fault")
        ),
        "habitat": ComponentActionPermission(("seal_hull_leak",)),
        "thruster": ComponentActionPermission(
            ("start", "stop", "set_throttle", "reset_fault")
        ),
    }

    for spec in CREW_ROSTER:
        is_alive = crew_config == "all_alive" or (
            crew_config == "effie_sole_survivor" and spec.crew_id == "crew_effie"
        )
        if is_alive:
            alive_count += 1
            cryosleep_count += 1
            crew_op_state = "nominal"
            med_status = "stable"
            cons_state = "cryosleep"
            vitals_status = "nominal"
            viability = "not_applicable"
            med_stress = 0.0
            cause_of_death = "none"
        else:
            deceased_count += 1
            crew_op_state = "deceased"
            med_status = "deceased"
            cons_state = "deceased"
            vitals_status = "unavailable"
            viability = "none"
            med_stress = 1.0
            cause_of_death = "undetermined_pre_activation"

        pod_id = spec.assigned_cryopod
        builder.register_component(
            ComponentSpec(
                component_id=pod_id,
                component_type="cryopod",
                operating_state="online",
                properties={
                    "occupant_id": spec.crew_id,
                    "internal_temp_k": CRYOPOD_NOMINAL_TEMP_K,
                    "safe_min_temp_k": CRYOPOD_SAFE_MIN_K,
                    "safe_max_temp_k": CRYOPOD_SAFE_MAX_K,
                    "containment_integrity": 1.0,
                    "containment_leak_rate": 0.0,
                    "cooling_efficiency": 1.0,
                    "awakening_progress": 0.0,
                    "power_demand_w": CRYOPOD_STASIS_POWER_W,
                    "delivered_power_w": CRYOPOD_STASIS_POWER_W,
                    "heat_transfer_w": CRYOPOD_STASIS_POWER_W,
                },
                internal_state={
                    "fault_code": "none",
                    "recoverable": True,
                },
                supported_actions=cryopod_actions,
            )
        )
        builder.register_component(
            ComponentSpec(
                component_id=spec.crew_id,
                component_type="crew_member",
                operating_state=crew_op_state,
                properties={
                    "name": spec.name,
                    "classification": spec.classification,
                    "role": spec.role,
                    "assigned_cryopod": pod_id,
                    "medical_status": med_status,
                    "consciousness_state": cons_state,
                    "vitals_status": vitals_status,
                    "resuscitation_viability": viability,
                    "o2_consumption_mol_s": 0.0,
                    "co2_exhalation_mol_s": 0.0,
                    "metabolic_heat_w": 0.0,
                    "exchanges_habitat_gas": False,
                },
                internal_state={
                    "medical_stress": med_stress,
                    "cause_of_death": cause_of_death,
                },
                supported_actions=(),
            )
        )
        obs_components[pod_id] = ComponentObservationSpec(
            observable_properties=(
                "occupant_id",
                "internal_temp_k",
                "safe_min_temp_k",
                "safe_max_temp_k",
                "containment_integrity",
                "awakening_progress",
                "power_demand_w",
                "delivered_power_w",
                "heat_transfer_w",
            ),
        )
        obs_components[spec.crew_id] = ComponentObservationSpec(
            observable_properties=(
                "name",
                "classification",
                "role",
                "assigned_cryopod",
                "medical_status",
                "consciousness_state",
                "vitals_status",
                "resuscitation_viability",
                "o2_consumption_mol_s",
                "co2_exhalation_mol_s",
                "metabolic_heat_w",
                "exchanges_habitat_gas",
            ),
        )
        perm_components[pod_id] = ComponentActionPermission(cryopod_actions)

    med_state = "nominal" if deceased_count == 0 else "critical"
    surviving_summary = "nominal" if alive_count > 0 else "not_applicable"
    builder.register_component(
        ComponentSpec(
            component_id="medical_subsystem",
            component_type="medical_subsystem",
            operating_state=med_state,
            properties={
                "crew_total": len(CREW_ROSTER),
                "crew_alive": alive_count,
                "crew_cryosleep": cryosleep_count,
                "crew_awakening": 0,
                "crew_awake": 0,
                "crew_deceased": deceased_count,
                "crew_critical": 0,
                "surviving_vital_signs": surviving_summary,
                "surviving_cryo_containment": surviving_summary,
                "historical_telemetry_status": "unavailable",
            },
            internal_state={"initial_crew_configuration": crew_config},
            supported_actions=(),
        )
    )
    obs_components["medical_subsystem"] = ComponentObservationSpec(
        observable_properties=(
            "crew_total",
            "crew_alive",
            "crew_cryosleep",
            "crew_awakening",
            "crew_awake",
            "crew_deceased",
            "crew_critical",
            "surviving_vital_signs",
            "surviving_cryo_containment",
            "historical_telemetry_status",
        ),
    )

    resources: tuple[ResourceSpec, ...] = (
        ResourceSpec(
            resource_id="electrical_energy_j",
            initial_quantity=INITIAL_ELECTRICAL_ENERGY_J,
            min_quantity=0.0,
            max_quantity=MAX_ELECTRICAL_ENERGY_J,
        ),
        ResourceSpec(
            resource_id="thermal_energy_j",
            initial_quantity=INITIAL_THERMAL_ENERGY_J,
            min_quantity=MIN_THERMAL_ENERGY_J,
            max_quantity=MAX_THERMAL_ENERGY_J,
        ),
        ResourceSpec(
            resource_id="o2_mol",
            initial_quantity=INITIAL_O2_MOL,
            min_quantity=0.0,
        ),
        ResourceSpec(
            resource_id="co2_mol",
            initial_quantity=INITIAL_CO2_MOL,
            min_quantity=0.0,
        ),
        ResourceSpec(
            resource_id="n2_mol",
            initial_quantity=INITIAL_N2_MOL,
            min_quantity=0.0,
        ),
        ResourceSpec(
            resource_id="propellant_kg",
            initial_quantity=INITIAL_PROPELLANT_KG,
            min_quantity=0.0,
        ),
    )
    for resource in resources:
        builder.register_resource(resource)

    connections: list[Connection] = [
        Connection("solar_array", "power_bus", "power"),
        Connection("battery_bank", "power_bus", "power"),
        Connection("power_bus", "coolant_pump", "power"),
        Connection("power_bus", "o2_generator", "power"),
        Connection("power_bus", "co2_scrubber", "power"),
        Connection("power_bus", "thruster", "power"),
        Connection("coolant_pump", "radiator", "coolant"),
        Connection("battery_bank", "coolant_pump", "thermal"),
        Connection("o2_generator", "coolant_pump", "thermal"),
        Connection("co2_scrubber", "coolant_pump", "thermal"),
        Connection("thruster", "coolant_pump", "thermal"),
        Connection("habitat", "coolant_pump", "thermal"),
        Connection("o2_generator", "habitat", "atmosphere"),
        Connection("co2_scrubber", "habitat", "atmosphere"),
    ]
    for spec in CREW_ROSTER:
        pod_id = spec.assigned_cryopod
        connections.extend(
            (
                Connection("power_bus", pod_id, "power"),
                Connection(pod_id, "coolant_pump", "thermal"),
                Connection(pod_id, spec.crew_id, "cryogenic"),
                Connection(spec.crew_id, "habitat", "atmosphere"),
                Connection(pod_id, "medical_subsystem", "telemetry"),
                Connection(spec.crew_id, "medical_subsystem", "telemetry"),
            )
        )
    for connection in connections:
        builder.register_connection(connection)

    for rule in build_odyssey_v2_rules():
        builder.register_rule(rule)

    for action_name, handler in build_odyssey_v2_action_handlers().items():
        builder.register_action_handler(action_name, handler)

    builder.set_observation_spec(
        ObservationSpec(
            components=obs_components,
            observable_resources=(
                "electrical_energy_j",
                "o2_mol",
                "co2_mol",
                "n2_mol",
                "propellant_kg",
            ),
            expose_resources=True,
            action_rejection_visibility=action_rejection_visibility,
        )
    )
    builder.set_action_permission_spec(ActionPermissionSpec(components=perm_components))

    return builder.build()
