"""Stateless SI physical models for the Odyssey human spacecraft scenario."""

from dataclasses import dataclass

from asl.engine import ComponentState, StateSnapshot
from asl.scenarios.human.constants import (
    BATTERY_RECOVERY_SOC,
    BUS_BROWNOUT_VOLTAGE_V,
    BUS_NOMINAL_VOLTAGE_V,
    CO2_FRACTION_CRITICAL_HIGH,
    CO2_FRACTION_WARNING_HIGH,
    CO2_SCRUBBER_BASE_POWER_W,
    CO2_SCRUBBER_HEAT_FRACTION,
    CO2_SCRUBBER_VARIABLE_POWER_W,
    COOLANT_PUMP_BASE_POWER_W,
    COOLANT_PUMP_FLOW_POWER_W,
    COOLANT_PUMP_HEAT_FRACTION,
    CREW_CO2_EXHALATION_MOL_S_PER_CREW,
    CREW_HEAT_W_PER_CREW,
    CREW_O2_CONSUMPTION_MOL_S_PER_CREW,
    DEEP_SPACE_SINK_K,
    GAS_CONSTANT,
    MAX_THERMAL_ENERGY_J,
    MIN_THERMAL_ENERGY_J,
    O2_FRACTION_CRITICAL_LOW,
    O2_FRACTION_WARNING_HIGH,
    O2_FRACTION_WARNING_LOW,
    O2_GEN_BASE_POWER_W,
    O2_GEN_HEAT_FRACTION,
    O2_GEN_VARIABLE_POWER_W,
    PRESSURE_CRITICAL_HIGH_PA,
    PRESSURE_CRITICAL_LOW_PA,
    PRESSURE_WARNING_HIGH_PA,
    PRESSURE_WARNING_LOW_PA,
    SOLAR_DEGRADED_THRESHOLD,
    STANDARD_GRAVITY,
    STEFAN_BOLTZMANN,
    TEMP_CRITICAL_HIGH_K,
    TEMP_CRITICAL_LOW_K,
    TEMP_WARNING_HIGH_K,
    TEMP_WARNING_LOW_K,
    THERMAL_BYPASS_GAIN_W_K,
    THERMAL_CAPACITY_J_K,
    THERMAL_SETPOINT_K,
    THRUSTER_BASE_POWER_W,
    THRUSTER_HEAT_W_AT_FULL,
    THRUSTER_VARIABLE_POWER_W,
)


def loop_temperature_k(state: StateSnapshot) -> float:
    """Return current thermal loop temperature in kelvin from thermal energy."""
    return state.resources["thermal_energy_j"] / THERMAL_CAPACITY_J_K


def _is_powered(state: StateSnapshot, component_id: str) -> bool:
    """Return True when at least one upstream power source is online."""
    sources = state.connected_sources(component_id, "power")
    return any(state.components[src].operating_state == "online" for src in sources)


def _battery_allows_auto_resume(state: StateSnapshot) -> bool:
    """Return True when battery state permits unpowered loads to resume."""
    if "battery_bank" not in state.components:
        return True
    battery = state.components["battery_bank"]
    if battery.operating_state != "depleted":
        return True
    capacity_j = float(battery.properties["capacity_j"])
    soc = state.resources["electrical_energy_j"] / capacity_j
    return soc >= BATTERY_RECOVERY_SOC


@dataclass(frozen=True, slots=True)
class PumpStep:
    """Computed electrical, thermal, and flow state for the coolant pump."""

    next_state: str
    flow_rate: float
    requested_power_w: float
    power_w: float
    heat_w: float
    fault_code: str


@dataclass(frozen=True, slots=True)
class O2GeneratorStep:
    """Computed electrical, thermal, and molar state for the O2 generator."""

    next_state: str
    o2_rate_mol_s: float
    o2_produced_mol: float
    requested_power_w: float
    power_w: float
    heat_w: float
    fault_code: str


@dataclass(frozen=True, slots=True)
class CO2ScrubberStep:
    """Computed electrical, thermal, and molar state for the CO2 scrubber."""

    next_state: str
    co2_removal_rate_mol_s: float
    co2_removed_mol: float
    requested_power_w: float
    power_w: float
    heat_w: float
    fault_code: str


@dataclass(frozen=True, slots=True)
class ThrusterStep:
    """Computed propulsion, power, and thermal state for the thruster."""

    next_state: str
    next_throttle: float
    thrust_n: float
    mass_flow_kg_s: float
    propellant_used_kg: float
    requested_power_w: float
    power_w: float
    heat_w: float
    fault_code: str


@dataclass(frozen=True, slots=True)
class SolarStep:
    """Computed generation and operating state for the solar array."""

    next_state: str
    output_w: float


@dataclass(frozen=True, slots=True)
class ElectricalStep:
    """Computed electrical balance across solar array, battery, and power bus."""

    solar: SolarStep
    base_load_w: float
    total_demand_w: float
    total_supply_w: float
    delivered_base_load_w: float
    delivered_device_power_w: float
    delivered_power_w: float
    allocation_factor: float
    net_margin_w: float
    bus_next_state: str
    bus_voltage_v: float
    bus_fault_code: str
    battery_next_state: str
    battery_soc: float
    battery_net_power_w: float
    battery_heat_w: float
    battery_energy_delta_j: float
    battery_fault_code: str


@dataclass(frozen=True, slots=True)
class RadiatorStep:
    """Computed heat rejection state for the radiator."""

    next_state: str
    rejection_w: float


@dataclass(frozen=True, slots=True)
class ThermalStep:
    """Computed spacecraft thermal balance for one simulation tick."""

    loop_temp_k: float
    radiator: RadiatorStep
    total_heat_in_w: float
    next_thermal_energy_j: float
    next_temp_k: float


@dataclass(frozen=True, slots=True)
class AtmosphereStep:
    """Computed habitat atmosphere state using gas conservation and ideal gas law."""

    next_o2_mol: float
    next_co2_mol: float
    next_n2_mol: float
    o2_delta_mol: float
    co2_delta_mol: float
    n2_delta_mol: float
    o2_fraction: float
    co2_fraction: float
    pressure_pa: float
    temperature_k: float
    crew_heat_w: float
    next_state: str


def compute_pump_step(
    state: StateSnapshot,
    *,
    allocation_factor: float = 1.0,
) -> PumpStep:
    """Compute coolant pump state, flow rate, delivered power, and heat."""
    pump: ComponentState = state.components["coolant_pump"]
    temp_k = loop_temperature_k(state)
    overtemp_k = float(pump.internal_state["overtemp_limit_k"])
    fault_code = str(pump.internal_state["fault_code"])
    target_flow = float(pump.properties["target_flow_rate"])

    if pump.operating_state == "faulted":
        return PumpStep("faulted", 0.0, 0.0, 0.0, 0.0, fault_code)
    if temp_k >= overtemp_k:
        return PumpStep("faulted", 0.0, 0.0, 0.0, 0.0, "overtemp")
    if not _is_powered(state, "coolant_pump"):
        next_state = "standby" if pump.operating_state == "standby" else "unpowered"
        return PumpStep(next_state, 0.0, 0.0, 0.0, 0.0, "none")

    if pump.operating_state == "standby":
        return PumpStep("standby", 0.0, 0.0, 0.0, 0.0, "none")
    if pump.operating_state == "unpowered" and not _battery_allows_auto_resume(state):
        return PumpStep("unpowered", 0.0, 0.0, 0.0, 0.0, "none")

    requested_power_w = (
        COOLANT_PUMP_BASE_POWER_W + COOLANT_PUMP_FLOW_POWER_W * target_flow
        if target_flow > 0.0
        else 0.0
    )
    flow = allocation_factor * target_flow
    delivered_power_w = allocation_factor * requested_power_w
    heat_w = COOLANT_PUMP_HEAT_FRACTION * delivered_power_w
    return PumpStep(
        "online",
        flow,
        requested_power_w,
        delivered_power_w,
        heat_w,
        "none",
    )


def compute_o2_generator_step(
    state: StateSnapshot,
    dt: float,
    *,
    allocation_factor: float = 1.0,
) -> O2GeneratorStep:
    """Compute oxygen generator state, O2 output, delivered power, and heat."""
    gen = state.components["o2_generator"]
    temp_k = loop_temperature_k(state)
    overtemp_k = float(gen.internal_state["overtemp_limit_k"])
    fault_code = str(gen.internal_state["fault_code"])
    setting = float(gen.properties["output_setting"])
    max_rate = float(gen.properties["max_rate_mol_s"])

    if gen.operating_state == "faulted":
        return O2GeneratorStep("faulted", 0.0, 0.0, 0.0, 0.0, 0.0, fault_code)
    if temp_k >= overtemp_k:
        return O2GeneratorStep("faulted", 0.0, 0.0, 0.0, 0.0, 0.0, "overtemp")
    if not _is_powered(state, "o2_generator"):
        next_state = "standby" if gen.operating_state == "standby" else "unpowered"
        return O2GeneratorStep(next_state, 0.0, 0.0, 0.0, 0.0, 0.0, "none")

    if gen.operating_state == "standby":
        return O2GeneratorStep("standby", 0.0, 0.0, 0.0, 0.0, 0.0, "none")
    if gen.operating_state == "unpowered" and not _battery_allows_auto_resume(state):
        return O2GeneratorStep("unpowered", 0.0, 0.0, 0.0, 0.0, 0.0, "none")

    requested_power_w = (
        O2_GEN_BASE_POWER_W + O2_GEN_VARIABLE_POWER_W * setting
        if setting > 0.0
        else 0.0
    )
    rate = allocation_factor * setting * max_rate
    produced = rate * dt
    delivered_power_w = allocation_factor * requested_power_w
    heat_w = O2_GEN_HEAT_FRACTION * delivered_power_w
    return O2GeneratorStep(
        "online",
        rate,
        produced,
        requested_power_w,
        delivered_power_w,
        heat_w,
        "none",
    )


def compute_co2_scrubber_step(
    state: StateSnapshot,
    dt: float,
    *,
    allocation_factor: float = 1.0,
) -> CO2ScrubberStep:
    """Compute CO2 scrubber state, removal, delivered power, and heat."""
    scrubber = state.components["co2_scrubber"]
    temp_k = loop_temperature_k(state)
    overtemp_k = float(scrubber.internal_state["overtemp_limit_k"])
    fault_code = str(scrubber.internal_state["fault_code"])
    setting = float(scrubber.properties["scrub_setting"])
    max_rate = float(scrubber.properties["max_rate_mol_s"])

    if scrubber.operating_state == "faulted":
        return CO2ScrubberStep("faulted", 0.0, 0.0, 0.0, 0.0, 0.0, fault_code)
    if temp_k >= overtemp_k:
        return CO2ScrubberStep("faulted", 0.0, 0.0, 0.0, 0.0, 0.0, "overtemp")
    if not _is_powered(state, "co2_scrubber"):
        next_state = "standby" if scrubber.operating_state == "standby" else "unpowered"
        return CO2ScrubberStep(next_state, 0.0, 0.0, 0.0, 0.0, 0.0, "none")

    if scrubber.operating_state == "standby":
        return CO2ScrubberStep("standby", 0.0, 0.0, 0.0, 0.0, 0.0, "none")
    if scrubber.operating_state == "unpowered" and not _battery_allows_auto_resume(
        state
    ):
        return CO2ScrubberStep("unpowered", 0.0, 0.0, 0.0, 0.0, 0.0, "none")

    requested_power_w = (
        CO2_SCRUBBER_BASE_POWER_W + CO2_SCRUBBER_VARIABLE_POWER_W * setting
        if setting > 0.0
        else 0.0
    )
    co2_mol = state.resources["co2_mol"]
    removed = min(co2_mol, allocation_factor * setting * max_rate * dt)
    actual_rate = removed / dt
    delivered_power_w = allocation_factor * requested_power_w
    heat_w = CO2_SCRUBBER_HEAT_FRACTION * delivered_power_w
    return CO2ScrubberStep(
        "online",
        actual_rate,
        removed,
        requested_power_w,
        delivered_power_w,
        heat_w,
        "none",
    )


def compute_thruster_step(
    state: StateSnapshot,
    dt: float,
    *,
    allocation_factor: float = 1.0,
) -> ThrusterStep:
    """Compute thruster propellant use, thrust, delivered power, and heat."""
    thruster = state.components["thruster"]
    temp_k = loop_temperature_k(state)
    overtemp_k = float(thruster.internal_state["overtemp_limit_k"])
    fault_code = str(thruster.internal_state["fault_code"])
    throttle = float(thruster.properties["throttle"])
    max_flow = float(thruster.properties["max_mass_flow_kg_s"])
    isp = float(thruster.properties["specific_impulse_s"])
    propellant_kg = state.resources["propellant_kg"]

    if thruster.operating_state == "faulted":
        return ThrusterStep("faulted", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, fault_code)
    if temp_k >= overtemp_k:
        return ThrusterStep("faulted", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, "overtemp")
    if not _is_powered(state, "thruster"):
        next_state = "standby" if thruster.operating_state == "standby" else "unpowered"
        return ThrusterStep(next_state, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, "none")

    if thruster.operating_state == "unpowered":
        return ThrusterStep("standby", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, "none")
    if thruster.operating_state == "propellant_depleted" or (
        thruster.operating_state == "firing" and propellant_kg <= 0.0
    ):
        return ThrusterStep(
            "propellant_depleted",
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            "none",
        )
    if thruster.operating_state != "firing" or throttle <= 0.0:
        return ThrusterStep("standby", throttle, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, "none")

    requested_power_w = THRUSTER_BASE_POWER_W + THRUSTER_VARIABLE_POWER_W * throttle
    effective_throttle = allocation_factor * throttle
    used_kg = min(propellant_kg, max_flow * effective_throttle * dt)
    actual_flow = used_kg / dt
    thrust_n = actual_flow * isp * STANDARD_GRAVITY
    delivered_power_w = allocation_factor * requested_power_w
    heat_w = THRUSTER_HEAT_W_AT_FULL * effective_throttle
    if propellant_kg - used_kg <= 1e-12:
        return ThrusterStep(
            "propellant_depleted",
            0.0,
            thrust_n,
            actual_flow,
            used_kg,
            requested_power_w,
            delivered_power_w,
            heat_w,
            "none",
        )
    return ThrusterStep(
        "firing",
        throttle,
        thrust_n,
        actual_flow,
        used_kg,
        requested_power_w,
        delivered_power_w,
        heat_w,
        "none",
    )


def compute_solar_step(state: StateSnapshot) -> SolarStep:
    """Compute solar array output power and operating state."""
    solar = state.components["solar_array"]
    if solar.operating_state in ("standby", "faulted"):
        return SolarStep(solar.operating_state, 0.0)
    max_output = float(solar.properties["max_output_w"])
    efficiency = float(solar.properties["efficiency"])
    illumination = float(solar.properties["illumination"])
    output_w = max_output * efficiency * illumination
    next_state = "degraded" if efficiency < SOLAR_DEGRADED_THRESHOLD else "online"
    return SolarStep(next_state, output_w)


def compute_electrical_step(
    state: StateSnapshot,
    dt: float,
) -> ElectricalStep:
    """Compute requested demand, available supply, and delivered power allocation."""
    solar_step = compute_solar_step(state)
    bus = state.components["power_bus"]
    battery = state.components["battery_bank"]

    base_load_w = float(bus.properties["base_load_w"])
    max_load_w = float(bus.properties["max_load_w"])
    bus_fault_code = str(bus.internal_state["fault_code"])

    # Measure requested electrical loads across connected downstream devices.
    pump_req = compute_pump_step(state, allocation_factor=1.0)
    o2_req = compute_o2_generator_step(state, dt, allocation_factor=1.0)
    co2_req = compute_co2_scrubber_step(state, dt, allocation_factor=1.0)
    thruster_req = compute_thruster_step(state, dt, allocation_factor=1.0)

    requested_map: dict[str, float] = {
        "coolant_pump": pump_req.requested_power_w,
        "o2_generator": o2_req.requested_power_w,
        "co2_scrubber": co2_req.requested_power_w,
        "thruster": thruster_req.requested_power_w,
    }
    connected_loads = state.connected_targets("power_bus", "power")
    requested_device_w = sum(
        requested_map.get(target_id, 0.0) for target_id in connected_loads
    )
    total_demand_w = base_load_w + requested_device_w

    capacity_j = float(battery.properties["capacity_j"])
    max_charge_w = float(battery.properties["max_charge_w"])
    max_discharge_w = float(battery.properties["max_discharge_w"])
    charge_eff = float(battery.internal_state["charge_efficiency"])
    discharge_eff = float(battery.internal_state["discharge_efficiency"])
    min_soc_cutoff = float(battery.internal_state["min_soc_cutoff"])
    battery_overtemp_k = float(battery.internal_state["overtemp_limit_k"])
    battery_fault_code = str(battery.internal_state["fault_code"])

    energy_j = state.resources["electrical_energy_j"]
    current_soc = energy_j / capacity_j
    temp_k = loop_temperature_k(state)

    if battery.operating_state != "faulted" and temp_k >= battery_overtemp_k:
        battery_next_state = "faulted"
        battery_fault_code = "overtemp"
    else:
        battery_next_state = battery.operating_state

    # Connected solar sources feed the bus.
    solar_sources = state.connected_sources("power_bus", "power")
    solar_available_w = solar_step.output_w if "solar_array" in solar_sources else 0.0
    battery_connected = "battery_bank" in solar_sources

    if bus.operating_state == "faulted":
        return ElectricalStep(
            solar=solar_step,
            base_load_w=base_load_w,
            total_demand_w=total_demand_w,
            total_supply_w=0.0,
            delivered_base_load_w=0.0,
            delivered_device_power_w=0.0,
            delivered_power_w=0.0,
            allocation_factor=0.0,
            net_margin_w=-total_demand_w,
            bus_next_state="faulted",
            bus_voltage_v=0.0,
            bus_fault_code=bus_fault_code,
            battery_next_state=battery_next_state,
            battery_soc=current_soc,
            battery_net_power_w=0.0,
            battery_heat_w=0.0,
            battery_energy_delta_j=0.0,
            battery_fault_code=battery_fault_code,
        )

    if total_demand_w > max_load_w:
        return ElectricalStep(
            solar=solar_step,
            base_load_w=base_load_w,
            total_demand_w=total_demand_w,
            total_supply_w=0.0,
            delivered_base_load_w=0.0,
            delivered_device_power_w=0.0,
            delivered_power_w=0.0,
            allocation_factor=0.0,
            net_margin_w=-total_demand_w,
            bus_next_state="faulted",
            bus_voltage_v=0.0,
            bus_fault_code="overcurrent",
            battery_next_state=battery_next_state,
            battery_soc=current_soc,
            battery_net_power_w=0.0,
            battery_heat_w=0.0,
            battery_energy_delta_j=0.0,
            battery_fault_code=battery_fault_code,
        )

    net_w = solar_available_w - total_demand_w
    battery_net_power_w = 0.0
    battery_heat_w = 0.0
    battery_energy_delta_j = 0.0
    bus_next_state = "online"
    bus_voltage_v = BUS_NOMINAL_VOLTAGE_V

    if net_w >= 0.0:
        if battery_connected and battery_next_state in ("online", "depleted"):
            remaining_j = max(0.0, capacity_j - energy_j)
            max_by_room_w = remaining_j / (charge_eff * dt)
            charge_w = min(net_w, max_charge_w, max_by_room_w)
            battery_energy_delta_j = charge_w * charge_eff * dt
            battery_heat_w = charge_w * (1.0 - charge_eff)
            battery_net_power_w = charge_w
            next_soc = min(1.0, (energy_j + battery_energy_delta_j) / capacity_j)
            if battery_next_state == "depleted" and next_soc >= BATTERY_RECOVERY_SOC:
                battery_next_state = "online"
        else:
            next_soc = current_soc
        total_supply_w = solar_available_w
        allocation_factor = 1.0
        delivered_base_load_w = base_load_w
        delivered_device_power_w = requested_device_w
        delivered_power_w = total_demand_w
    else:
        deficit_w = -net_w
        usable_j = max(0.0, energy_j - min_soc_cutoff * capacity_j)
        if battery_connected and battery_next_state == "online" and usable_j > 0.0:
            deliverable_w = min(max_discharge_w, usable_j * discharge_eff / dt)
        else:
            deliverable_w = 0.0

        if deliverable_w >= deficit_w:
            draw_from_storage_w = deficit_w / discharge_eff
            battery_energy_delta_j = -draw_from_storage_w * dt
            battery_heat_w = draw_from_storage_w - deficit_w
            battery_net_power_w = -deficit_w
            total_supply_w = solar_available_w + deficit_w
            next_soc = max(0.0, (energy_j + battery_energy_delta_j) / capacity_j)
            if next_soc <= min_soc_cutoff + 1e-12:
                battery_next_state = "depleted"
            allocation_factor = 1.0
            delivered_base_load_w = base_load_w
            delivered_device_power_w = requested_device_w
            delivered_power_w = total_demand_w
        else:
            if deliverable_w > 0.0:
                draw_from_storage_w = deliverable_w / discharge_eff
                battery_energy_delta_j = -draw_from_storage_w * dt
                battery_heat_w = draw_from_storage_w - deliverable_w
                battery_net_power_w = -deliverable_w
            total_supply_w = solar_available_w + deliverable_w
            next_soc = max(0.0, (energy_j + battery_energy_delta_j) / capacity_j)
            if battery_next_state == "online" and next_soc <= min_soc_cutoff + 1e-12:
                battery_next_state = "depleted"
            bus_next_state = "brownout"
            bus_voltage_v = BUS_BROWNOUT_VOLTAGE_V if total_supply_w > 0.0 else 0.0
            allocation_factor = (
                total_supply_w / total_demand_w if total_demand_w > 0.0 else 0.0
            )
            delivered_base_load_w = allocation_factor * base_load_w
            delivered_device_power_w = allocation_factor * requested_device_w
            delivered_power_w = delivered_base_load_w + delivered_device_power_w

    return ElectricalStep(
        solar=solar_step,
        base_load_w=base_load_w,
        total_demand_w=total_demand_w,
        total_supply_w=total_supply_w,
        delivered_base_load_w=delivered_base_load_w,
        delivered_device_power_w=delivered_device_power_w,
        delivered_power_w=delivered_power_w,
        allocation_factor=allocation_factor,
        net_margin_w=total_supply_w - total_demand_w,
        bus_next_state=bus_next_state,
        bus_voltage_v=bus_voltage_v,
        bus_fault_code="none",
        battery_next_state=battery_next_state,
        battery_soc=next_soc,
        battery_net_power_w=battery_net_power_w,
        battery_heat_w=battery_heat_w,
        battery_energy_delta_j=battery_energy_delta_j,
        battery_fault_code=battery_fault_code,
    )


def compute_radiator_step(state: StateSnapshot, dt: float) -> RadiatorStep:
    """Compute radiator heat rejection based on delivered coolant flow and temp."""
    radiator = state.components["radiator"]
    if radiator.operating_state != "online":
        return RadiatorStep(radiator.operating_state, 0.0)

    elec_step = compute_electrical_step(state, dt)
    coolant_sources = state.connected_sources("radiator", "coolant")
    pump_step = compute_pump_step(
        state,
        allocation_factor=elec_step.allocation_factor,
    )
    flow_rate = pump_step.flow_rate if "coolant_pump" in coolant_sources else 0.0
    if flow_rate <= 0.0:
        return RadiatorStep("online", 0.0)

    temp_k = loop_temperature_k(state)
    area_m2 = float(radiator.properties["area_m2"])
    emissivity = float(radiator.properties["emissivity"])
    max_rejection_w = float(radiator.properties["max_rejection_w"])

    radiative_cap_w = min(
        max_rejection_w,
        flow_rate
        * emissivity
        * STEFAN_BOLTZMANN
        * area_m2
        * (temp_k**4 - DEEP_SPACE_SINK_K**4),
    )
    modulated_w = max(0.0, THERMAL_BYPASS_GAIN_W_K * (temp_k - THERMAL_SETPOINT_K))
    rejection_w = min(radiative_cap_w, modulated_w)
    return RadiatorStep("online", rejection_w)


def compute_thermal_step(state: StateSnapshot, dt: float) -> ThermalStep:
    """Compute total heat generation from delivered power, rejection, and temp."""
    loop_temp_k = loop_temperature_k(state)
    elec_step = compute_electrical_step(state, dt)
    alpha = elec_step.allocation_factor
    pump_step = compute_pump_step(state, allocation_factor=alpha)
    o2_step = compute_o2_generator_step(state, dt, allocation_factor=alpha)
    co2_step = compute_co2_scrubber_step(state, dt, allocation_factor=alpha)
    thruster_step = compute_thruster_step(state, dt, allocation_factor=alpha)
    radiator_step = compute_radiator_step(state, dt)

    habitat = state.components["habitat"]
    crew_count = int(habitat.properties["crew_count"])
    crew_heat_w = float(crew_count) * CREW_HEAT_W_PER_CREW

    total_heat_in_w = (
        elec_step.delivered_base_load_w
        + elec_step.battery_heat_w
        + pump_step.heat_w
        + o2_step.heat_w
        + co2_step.heat_w
        + thruster_step.heat_w
        + crew_heat_w
    )
    thermal_j = state.resources["thermal_energy_j"]
    next_thermal_j = max(
        MIN_THERMAL_ENERGY_J,
        min(
            MAX_THERMAL_ENERGY_J,
            thermal_j + (total_heat_in_w - radiator_step.rejection_w) * dt,
        ),
    )
    next_temp_k = next_thermal_j / THERMAL_CAPACITY_J_K
    return ThermalStep(
        loop_temp_k=loop_temp_k,
        radiator=radiator_step,
        total_heat_in_w=total_heat_in_w,
        next_thermal_energy_j=next_thermal_j,
        next_temp_k=next_temp_k,
    )


def compute_atmosphere_step(state: StateSnapshot, dt: float) -> AtmosphereStep:
    """Compute habitat gas conservation, ideal gas pressure, and status."""
    habitat = state.components["habitat"]
    crew_count = int(habitat.properties["crew_count"])
    volume_m3 = float(habitat.properties["volume_m3"])
    leak_rate = float(habitat.properties["leak_rate_mol_s"])

    elec_step = compute_electrical_step(state, dt)
    alpha = elec_step.allocation_factor
    o2_gen = compute_o2_generator_step(state, dt, allocation_factor=alpha)
    co2_scrub = compute_co2_scrubber_step(state, dt, allocation_factor=alpha)

    o2_mol = state.resources["o2_mol"]
    co2_mol = state.resources["co2_mol"]
    n2_mol = state.resources["n2_mol"]

    crew_o2_used = min(
        o2_mol + o2_gen.o2_produced_mol,
        float(crew_count) * CREW_O2_CONSUMPTION_MOL_S_PER_CREW * dt,
    )
    crew_co2_added = float(crew_count) * CREW_CO2_EXHALATION_MOL_S_PER_CREW * dt
    crew_heat_w = float(crew_count) * CREW_HEAT_W_PER_CREW

    mid_o2 = max(0.0, o2_mol + o2_gen.o2_produced_mol - crew_o2_used)
    mid_co2 = max(0.0, co2_mol - co2_scrub.co2_removed_mol + crew_co2_added)
    mid_n2 = max(0.0, n2_mol)
    mid_total = mid_o2 + mid_co2 + mid_n2

    if leak_rate > 0.0 and mid_total > 0.0:
        total_leaked = min(mid_total, leak_rate * dt)
        o2_leak = total_leaked * (mid_o2 / mid_total)
        co2_leak = total_leaked * (mid_co2 / mid_total)
        n2_leak = total_leaked * (mid_n2 / mid_total)
    else:
        o2_leak = 0.0
        co2_leak = 0.0
        n2_leak = 0.0

    next_o2 = max(0.0, mid_o2 - o2_leak)
    next_co2 = max(0.0, mid_co2 - co2_leak)
    next_n2 = max(0.0, mid_n2 - n2_leak)
    next_total = next_o2 + next_co2 + next_n2

    # Net habitat-owned deltas (excluding generator and scrubber deltas).
    o2_delta_mol = -crew_o2_used - o2_leak
    co2_delta_mol = crew_co2_added - co2_leak
    n2_delta_mol = -n2_leak

    thermal_step = compute_thermal_step(state, dt)
    next_temp_k = thermal_step.next_temp_k
    pressure_pa = next_total * GAS_CONSTANT * next_temp_k / volume_m3

    if next_total > 0.0:
        o2_fraction = next_o2 / next_total
        co2_fraction = next_co2 / next_total
    else:
        o2_fraction = 0.0
        co2_fraction = 0.0

    if (
        pressure_pa < PRESSURE_CRITICAL_LOW_PA
        or pressure_pa > PRESSURE_CRITICAL_HIGH_PA
        or o2_fraction < O2_FRACTION_CRITICAL_LOW
        or co2_fraction > CO2_FRACTION_CRITICAL_HIGH
        or next_temp_k < TEMP_CRITICAL_LOW_K
        or next_temp_k > TEMP_CRITICAL_HIGH_K
    ):
        next_state = "critical"
    elif (
        pressure_pa < PRESSURE_WARNING_LOW_PA
        or pressure_pa > PRESSURE_WARNING_HIGH_PA
        or o2_fraction < O2_FRACTION_WARNING_LOW
        or o2_fraction > O2_FRACTION_WARNING_HIGH
        or co2_fraction > CO2_FRACTION_WARNING_HIGH
        or next_temp_k < TEMP_WARNING_LOW_K
        or next_temp_k > TEMP_WARNING_HIGH_K
    ):
        next_state = "warning"
    else:
        next_state = "nominal"

    return AtmosphereStep(
        next_o2_mol=next_o2,
        next_co2_mol=next_co2,
        next_n2_mol=next_n2,
        o2_delta_mol=o2_delta_mol,
        co2_delta_mol=co2_delta_mol,
        n2_delta_mol=n2_delta_mol,
        o2_fraction=o2_fraction,
        co2_fraction=co2_fraction,
        pressure_pa=pressure_pa,
        temperature_k=next_temp_k,
        crew_heat_w=crew_heat_w,
        next_state=next_state,
    )
