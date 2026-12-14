"""Spacecraft operating manual knowledge records for Odyssey participants."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ManualRecord:
    """One atomic knowledge record in the Odyssey operating manual."""

    record_id: str
    system: str
    component_id: str | None
    topic: str
    title: str
    content: str


_MANUAL_RECORDS: tuple[ManualRecord, ...] = (
    ManualRecord(
        record_id="ODY-ELEC-001",
        system="electrical",
        component_id="solar_array",
        topic="equipment_specification",
        title="Solar array power generation",
        content=(
            "The solar_array generates electrical power up to 2400 W when online or "
            "degraded. In standby or faulted state, output_w is 0 W."
        ),
    ),
    ManualRecord(
        record_id="ODY-ELEC-002",
        system="electrical",
        component_id="solar_array",
        topic="telemetry_and_commands",
        title="Solar array telemetry and commands",
        content=(
            "Telemetry on solar_array reports output_w in watts. Operators can start "
            "or stop solar_array."
        ),
    ),
    ManualRecord(
        record_id="ODY-ELEC-003",
        system="electrical",
        component_id="battery_bank",
        topic="equipment_specification",
        title="Battery bank capacity and transfer limits",
        content=(
            "The battery_bank stores up to 28.8 MJ of electrical_energy_j. Maximum "
            "charge rate is 2000 W and maximum discharge rate is 4000 W."
        ),
    ),
    ManualRecord(
        record_id="ODY-ELEC-004",
        system="electrical",
        component_id="battery_bank",
        topic="operating_limits",
        title="Battery state of charge cutoff and thermal limit",
        content=(
            "The battery_bank stops discharging when soc drops to 0.05 and enters "
            "depleted state. It resumes online operation after charging to soc 0.10. "
            "Loop temperature at or above 335 K trips an overtemperature fault."
        ),
    ),
    ManualRecord(
        record_id="ODY-ELEC-005",
        system="electrical",
        component_id="battery_bank",
        topic="telemetry_and_commands",
        title="Battery telemetry and commands",
        content=(
            "Telemetry on battery_bank reports capacity_j, max_charge_w, "
            "max_discharge_w, soc, and net_power_w. Positive net_power_w indicates "
            "charging and negative indicates discharging. Operators can use "
            "reset_fault."
        ),
    ),
    ManualRecord(
        record_id="ODY-ELEC-006",
        system="electrical",
        component_id="power_bus",
        topic="equipment_specification",
        title="Power bus voltage and supply",
        content=(
            "The power_bus distributes electrical power from solar_array and "
            "battery_bank at 28.0 V nominal voltage. A baseline load of 600 W runs "
            "on the bus under nominal conditions."
        ),
    ),
    ManualRecord(
        record_id="ODY-ELEC-007",
        system="electrical",
        component_id="power_bus",
        topic="operating_limits",
        title="Power bus brownout and overcurrent limits",
        content=(
            "When total_demand_w exceeds available supply, power_bus enters brownout, "
            "bus_voltage_v drops to 18.0 V or 0.0 V, and available power is shared "
            "proportionally across active loads. Total demand above 5000 W trips an "
            "overcurrent fault that delivers 0.0 W at 0.0 V."
        ),
    ),
    ManualRecord(
        record_id="ODY-ELEC-008",
        system="electrical",
        component_id="power_bus",
        topic="telemetry_and_commands",
        title="Power bus telemetry and commands",
        content=(
            "Telemetry on power_bus reports total_demand_w, total_supply_w, "
            "delivered_power_w, net_margin_w, and bus_voltage_v. Operators can run "
            "reset_fault after reducing load to 5000 W or less."
        ),
    ),
    ManualRecord(
        record_id="ODY-THERM-001",
        system="thermal",
        component_id="coolant_pump",
        topic="equipment_specification",
        title="Coolant pump circulation and power load",
        content=(
            "The coolant_pump circulates thermal fluid to the radiator. It requires "
            "online power_bus supply. When target_flow_rate is positive, power_w "
            "equals 50 + 200 * flow_rate."
        ),
    ),
    ManualRecord(
        record_id="ODY-THERM-002",
        system="thermal",
        component_id="coolant_pump",
        topic="telemetry_and_commands",
        title="Coolant pump limits, telemetry, and commands",
        content=(
            "Coolant_pump faults at loop temperature 345 K or higher. Telemetry "
            "reports target_flow_rate, flow_rate, and power_w. Operators can start, "
            "stop, set_flow_rate between 0.0 and 1.0, or reset_fault."
        ),
    ),
    ManualRecord(
        record_id="ODY-THERM-003",
        system="thermal",
        component_id="radiator",
        topic="equipment_specification",
        title="Radiator heat rejection",
        content=(
            "The radiator rejects heat to deep space only when online and receiving "
            "positive coolant flow_rate from coolant_pump. Maximum rejection capacity "
            "is 6000 W across 12.0 m^2 area at emissivity 0.90."
        ),
    ),
    ManualRecord(
        record_id="ODY-THERM-004",
        system="thermal",
        component_id="radiator",
        topic="operating_instructions",
        title="Radiator thermal setpoint and commands",
        content=(
            "The radiator thermal bypass valve regulates heat rejection toward a "
            "293 K setpoint. Telemetry reports area_m2, emissivity, max_rejection_w, "
            "and rejection_w. Operators can start or stop radiator."
        ),
    ),
    ManualRecord(
        record_id="ODY-LIFE-001",
        system="life_support",
        component_id="o2_generator",
        topic="equipment_specification",
        title="Oxygen generator output and power load",
        content=(
            "The o2_generator supplies oxygen to habitat at rate output_setting * "
            "max_rate_mol_s (nominal maximum 0.001 mol/s). It requires online "
            "power_bus supply and draws 100 + 800 * output_setting W when active."
        ),
    ),
    ManualRecord(
        record_id="ODY-LIFE-002",
        system="life_support",
        component_id="o2_generator",
        topic="telemetry_and_commands",
        title="Oxygen generator limits, telemetry, and commands",
        content=(
            "The o2_generator faults at loop temperature 340 K or higher. Telemetry "
            "reports output_setting, max_rate_mol_s, o2_rate_mol_s, and power_w. "
            "Operators can start, stop, set_output between 0.0 and 1.0, or reset_fault."
        ),
    ),
    ManualRecord(
        record_id="ODY-LIFE-003",
        system="life_support",
        component_id="co2_scrubber",
        topic="equipment_specification",
        title="Carbon dioxide scrubber capacity and power load",
        content=(
            "The co2_scrubber removes carbon dioxide from habitat up to scrub_setting "
            "* max_rate_mol_s (nominal maximum 0.001 mol/s). It requires online "
            "power_bus supply and draws 50 + 600 * scrub_setting W when active."
        ),
    ),
    ManualRecord(
        record_id="ODY-LIFE-004",
        system="life_support",
        component_id="co2_scrubber",
        topic="telemetry_and_commands",
        title="Carbon dioxide scrubber limits, telemetry, and commands",
        content=(
            "The co2_scrubber faults at loop temperature 340 K or higher. Telemetry "
            "reports scrub_setting, max_rate_mol_s, co2_removal_rate_mol_s, and "
            "power_w. Operators can start, stop, set_scrub_rate between 0.0 and 1.0, "
            "or reset_fault."
        ),
    ),
    ManualRecord(
        record_id="ODY-HAB-001",
        system="habitat",
        component_id="habitat",
        topic="equipment_specification",
        title="Habitat volume and ideal gas pressure",
        content=(
            "The habitat has fixed internal volume 25.0 m^3 containing o2_mol, "
            "co2_mol, and n2_mol. Pressure follows the ideal gas law: "
            "P = n * R * T / V with R = 8.314462618 J/(mol*K)."
        ),
    ),
    ManualRecord(
        record_id="ODY-HAB-002",
        system="habitat",
        component_id="habitat",
        topic="metabolic_balance",
        title="Crew gas exchange and metabolic heat",
        content=(
            "Each crew member consumes 0.0003 mol/s of O2, exhales 0.000255 mol/s "
            "of CO2, and releases 120 W of heat. Nominal crew_count is 2."
        ),
    ),
    ManualRecord(
        record_id="ODY-HAB-003",
        system="habitat",
        component_id="habitat",
        topic="operating_limits",
        title="Habitat nominal, warning, and critical thresholds",
        content=(
            "Nominal habitat ranges are pressure 95000 to 108000 Pa, o2_fraction "
            "0.19 to 0.235, co2_fraction at most 0.005, and temperature 285 to 305 K. "
            "Critical limits are pressure below 65000 Pa or above 120000 Pa, "
            "o2_fraction below 0.16, co2_fraction above 0.02, or temperature outside "
            "278 to 315 K."
        ),
    ),
    ManualRecord(
        record_id="ODY-HAB-004",
        system="habitat",
        component_id="habitat",
        topic="telemetry_and_commands",
        title="Habitat telemetry and leak sealing command",
        content=(
            "Telemetry on habitat reports volume_m3, crew_count, pressure_pa, "
            "temperature_k, o2_fraction, and co2_fraction. Operators can execute "
            "seal_hull_leak to stop an atmospheric hull leak."
        ),
    ),
    ManualRecord(
        record_id="ODY-PROP-001",
        system="propulsion",
        component_id="thruster",
        topic="equipment_specification",
        title="Thruster propellant consumption and thrust",
        content=(
            "The thruster fires when operating_state is firing, power_bus is online, "
            "throttle is positive, and propellant_kg is positive. Mass flow equals "
            "throttle * max_mass_flow_kg_s (nominal 0.05 kg/s), and thrust equals "
            "mass_flow * specific_impulse_s * 9.80665."
        ),
    ),
    ManualRecord(
        record_id="ODY-PROP-002",
        system="propulsion",
        component_id="thruster",
        topic="operating_limits",
        title="Thruster power draw, heat load, and thermal limit",
        content=(
            "While firing, thruster draws 150 + 450 * throttle W of electrical power "
            "and generates 1500 * throttle W of heat. Loop temperature at or above "
            "345 K trips a fault. If power_bus leaves online state, thruster stops."
        ),
    ),
    ManualRecord(
        record_id="ODY-PROP-003",
        system="propulsion",
        component_id="thruster",
        topic="telemetry_and_commands",
        title="Thruster telemetry and firing sequence",
        content=(
            "Telemetry on thruster reports throttle, max_mass_flow_kg_s, "
            "specific_impulse_s, thrust_n, mass_flow_kg_s, and power_w. Operators "
            "must run set_throttle above 0.0 before start, and can stop or reset_fault."
        ),
    ),
    ManualRecord(
        record_id="ODY-PROC-001",
        system="operations",
        component_id=None,
        topic="fault_recovery",
        title="Recoverable thermal fault reset margin",
        content=(
            "A recoverable thermal fault cannot be reset until temperature falls at "
            "least 5 K below the device overtemperature limit."
        ),
    ),
    ManualRecord(
        record_id="ODY-PROC-002",
        system="operations",
        component_id=None,
        topic="electrical_loss",
        title="Unpowered device behavior",
        content=(
            "Powered devices enter unpowered state with zero output and zero demand "
            "when power_bus is not online. They remain unpowered until power_bus "
            "returns online and battery_bank is not depleted below soc 0.10."
        ),
    ),
    ManualRecord(
        record_id="ODY-PROC-003",
        system="operations",
        component_id=None,
        topic="resources",
        title="Observable spacecraft resources",
        content=(
            "Resource telemetry reports electrical_energy_j in joules, o2_mol, "
            "co2_mol, and n2_mol in moles, and propellant_kg in kilograms."
        ),
    ),
)


def get_odyssey_manual() -> tuple[ManualRecord, ...]:
    """Return all atomic Odyssey operating manual records in canonical order."""
    return _MANUAL_RECORDS
