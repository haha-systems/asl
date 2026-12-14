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
    SOLAR_MAX_OUTPUT_W,
    THERMAL_CAPACITY_J_K,
    THRUSTER_MAX_MASS_FLOW_KG_S,
    THRUSTER_OVERTEMP_LIMIT_K,
    THRUSTER_SPECIFIC_IMPULSE_S,
)
from asl.scenarios.human.rules import build_odyssey_action_handlers, build_odyssey_rules


def build_odyssey_scenario(
    *,
    time_step: float = DEFAULT_TIME_STEP_S,
    scenario_version: str = SCENARIO_VERSION,
    action_rejection_visibility: ActionRejectionVisibility = (
        ActionRejectionVisibility.GENERIC
    ),
) -> ScenarioDefinition:
    """Build the validated Odyssey human spacecraft ScenarioDefinition."""
    builder = ScenarioBuilder(
        scenario_id=SCENARIO_ID,
        scenario_version=scenario_version,
        time_step=time_step,
        conflict_policy=ConflictPolicy.REJECT,
    )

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
                "total_demand_w": 1_786.0,
                "total_supply_w": SOLAR_MAX_OUTPUT_W,
                "delivered_power_w": 1_786.0,
                "net_margin_w": SOLAR_MAX_OUTPUT_W - 1_786.0,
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
