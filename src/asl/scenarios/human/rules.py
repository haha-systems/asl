"""Stateless simulation rules and action handlers for Odyssey."""

from collections.abc import Sequence

from asl.engine import (
    Action,
    ActionContext,
    AddResourceDelta,
    FunctionActionHandler,
    FunctionRule,
    RuleContext,
    SetComponentProperty,
    SetInternalState,
    SetOperatingState,
    StateChange,
    StateSnapshot,
)
from asl.scenarios.human.constants import FAULT_RESET_COOLING_MARGIN_K
from asl.scenarios.human.physics import (
    compute_atmosphere_step,
    compute_co2_scrubber_step,
    compute_electrical_step,
    compute_o2_generator_step,
    compute_pump_step,
    compute_radiator_step,
    compute_solar_step,
    compute_thruster_step,
    loop_temperature_k,
)


def _solar_array_rule(context: RuleContext) -> Sequence[StateChange]:
    """Update solar array operating state and generated electrical power."""
    solar = compute_solar_step(context.state)
    return (
        SetOperatingState("solar_array", solar.next_state),
        SetComponentProperty("solar_array", "output_w", solar.output_w),
    )


def _electrical_bus_rule(context: RuleContext) -> Sequence[StateChange]:
    """Update power bus, battery bank, electrical energy, and bus/battery heat."""
    elec = compute_electrical_step(context.state, context.time_step)
    thermal_delta_j = (
        elec.delivered_base_load_w + elec.battery_heat_w
    ) * context.time_step
    return (
        SetOperatingState("power_bus", elec.bus_next_state),
        SetComponentProperty("power_bus", "total_demand_w", elec.total_demand_w),
        SetComponentProperty("power_bus", "total_supply_w", elec.total_supply_w),
        SetComponentProperty("power_bus", "delivered_power_w", elec.delivered_power_w),
        SetComponentProperty("power_bus", "net_margin_w", elec.net_margin_w),
        SetComponentProperty("power_bus", "bus_voltage_v", elec.bus_voltage_v),
        SetInternalState("power_bus", "fault_code", elec.bus_fault_code),
        SetOperatingState("battery_bank", elec.battery_next_state),
        SetComponentProperty("battery_bank", "soc", elec.battery_soc),
        SetComponentProperty(
            "battery_bank",
            "net_power_w",
            elec.battery_net_power_w,
        ),
        SetInternalState("battery_bank", "fault_code", elec.battery_fault_code),
        AddResourceDelta("electrical_energy_j", elec.battery_energy_delta_j),
        AddResourceDelta("thermal_energy_j", thermal_delta_j),
    )


def _coolant_pump_rule(context: RuleContext) -> Sequence[StateChange]:
    """Update coolant pump flow, delivered power, state, and thermal output."""
    elec = compute_electrical_step(context.state, context.time_step)
    pump = compute_pump_step(context.state, allocation_factor=elec.allocation_factor)
    return (
        SetOperatingState("coolant_pump", pump.next_state),
        SetComponentProperty("coolant_pump", "flow_rate", pump.flow_rate),
        SetComponentProperty("coolant_pump", "power_w", pump.power_w),
        SetInternalState("coolant_pump", "fault_code", pump.fault_code),
        AddResourceDelta("thermal_energy_j", pump.heat_w * context.time_step),
    )


def _radiator_rule(context: RuleContext) -> Sequence[StateChange]:
    """Update radiator heat rejection and subtract rejected thermal energy."""
    radiator = compute_radiator_step(context.state, context.time_step)
    return (
        SetOperatingState("radiator", radiator.next_state),
        SetComponentProperty("radiator", "rejection_w", radiator.rejection_w),
        AddResourceDelta("thermal_energy_j", -radiator.rejection_w * context.time_step),
    )


def _o2_generator_rule(context: RuleContext) -> Sequence[StateChange]:
    """Update oxygen generator state, O2 output, delivered power, and heat."""
    elec = compute_electrical_step(context.state, context.time_step)
    o2_step = compute_o2_generator_step(
        context.state,
        context.time_step,
        allocation_factor=elec.allocation_factor,
    )
    return (
        SetOperatingState("o2_generator", o2_step.next_state),
        SetComponentProperty("o2_generator", "o2_rate_mol_s", o2_step.o2_rate_mol_s),
        SetComponentProperty("o2_generator", "power_w", o2_step.power_w),
        SetInternalState("o2_generator", "fault_code", o2_step.fault_code),
        AddResourceDelta("o2_mol", o2_step.o2_produced_mol),
        AddResourceDelta("thermal_energy_j", o2_step.heat_w * context.time_step),
    )


def _co2_scrubber_rule(context: RuleContext) -> Sequence[StateChange]:
    """Update CO2 scrubber state, CO2 removal, delivered power, and heat."""
    elec = compute_electrical_step(context.state, context.time_step)
    co2_step = compute_co2_scrubber_step(
        context.state,
        context.time_step,
        allocation_factor=elec.allocation_factor,
    )
    return (
        SetOperatingState("co2_scrubber", co2_step.next_state),
        SetComponentProperty(
            "co2_scrubber",
            "co2_removal_rate_mol_s",
            co2_step.co2_removal_rate_mol_s,
        ),
        SetComponentProperty("co2_scrubber", "power_w", co2_step.power_w),
        SetInternalState("co2_scrubber", "fault_code", co2_step.fault_code),
        AddResourceDelta("co2_mol", -co2_step.co2_removed_mol),
        AddResourceDelta("thermal_energy_j", co2_step.heat_w * context.time_step),
    )


def _propulsion_rule(context: RuleContext) -> Sequence[StateChange]:
    """Update thruster state, propellant use, thrust, delivered power, and heat."""
    elec = compute_electrical_step(context.state, context.time_step)
    thruster = compute_thruster_step(
        context.state,
        context.time_step,
        allocation_factor=elec.allocation_factor,
    )
    return (
        SetOperatingState("thruster", thruster.next_state),
        SetComponentProperty("thruster", "throttle", thruster.next_throttle),
        SetComponentProperty("thruster", "thrust_n", thruster.thrust_n),
        SetComponentProperty("thruster", "mass_flow_kg_s", thruster.mass_flow_kg_s),
        SetComponentProperty("thruster", "power_w", thruster.power_w),
        SetInternalState("thruster", "fault_code", thruster.fault_code),
        AddResourceDelta("propellant_kg", -thruster.propellant_used_kg),
        AddResourceDelta("thermal_energy_j", thruster.heat_w * context.time_step),
    )


def _habitat_rule(context: RuleContext) -> Sequence[StateChange]:
    """Update habitat atmospheric gas balance, pressure, temperature, and state."""
    atmo = compute_atmosphere_step(context.state, context.time_step)
    return (
        AddResourceDelta("o2_mol", atmo.o2_delta_mol),
        AddResourceDelta("co2_mol", atmo.co2_delta_mol),
        AddResourceDelta("n2_mol", atmo.n2_delta_mol),
        AddResourceDelta("thermal_energy_j", atmo.crew_heat_w * context.time_step),
        SetOperatingState("habitat", atmo.next_state),
        SetComponentProperty("habitat", "pressure_pa", atmo.pressure_pa),
        SetComponentProperty("habitat", "temperature_k", atmo.temperature_k),
        SetComponentProperty("habitat", "o2_fraction", atmo.o2_fraction),
        SetComponentProperty("habitat", "co2_fraction", atmo.co2_fraction),
    )


def build_odyssey_rules() -> tuple[FunctionRule, ...]:
    """Create the ordered tuple of stateless Odyssey simulation rules."""
    return (
        FunctionRule("solar_array_rule", _solar_array_rule, priority=10),
        FunctionRule("electrical_bus_rule", _electrical_bus_rule, priority=20),
        FunctionRule("coolant_pump_rule", _coolant_pump_rule, priority=30),
        FunctionRule("radiator_rule", _radiator_rule, priority=40),
        FunctionRule("o2_generator_rule", _o2_generator_rule, priority=50),
        FunctionRule("co2_scrubber_rule", _co2_scrubber_rule, priority=60),
        FunctionRule("propulsion_rule", _propulsion_rule, priority=70),
        FunctionRule("habitat_rule", _habitat_rule, priority=80),
    )


def _validate_unit_interval(
    action: Action,
    param_name: str,
) -> str | None:
    """Validate that a required numeric parameter is finite and within [0, 1]."""
    value = action.parameters.get(param_name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return f"Parameter {param_name!r} must be a number."
    numeric = float(value)
    if numeric < 0.0 or numeric > 1.0:
        return f"Parameter {param_name!r} must be between 0.0 and 1.0."
    return None


def _validate_start(state: StateSnapshot, action: Action) -> str | None:
    """Validate starting an Odyssey device."""
    comp = state.components[action.component_id]
    if comp.operating_state == "faulted":
        return f"Component {action.component_id!r} is faulted."
    if action.component_id == "thruster":
        if state.resources["propellant_kg"] <= 0.0:
            return "No propellant remaining."
        if state.components["power_bus"].operating_state != "online":
            return "Power bus is not online."
        if float(comp.properties["throttle"]) <= 0.0:
            return "Thruster throttle must be greater than zero before starting."
    return None


def _execute_start(
    context: ActionContext,
    action: Action,
) -> Sequence[StateChange]:
    """Start an Odyssey device into its active operating state."""
    _ = context
    next_state = "firing" if action.component_id == "thruster" else "online"
    return (SetOperatingState(action.component_id, next_state),)


def _validate_stop(state: StateSnapshot, action: Action) -> str | None:
    """Validate stopping an Odyssey device."""
    comp = state.components[action.component_id]
    if comp.operating_state == "faulted":
        return f"Component {action.component_id!r} is faulted."
    return None


def _execute_stop(
    context: ActionContext,
    action: Action,
) -> Sequence[StateChange]:
    """Stop an Odyssey device into standby."""
    _ = context
    if action.component_id == "thruster":
        return (
            SetOperatingState("thruster", "standby"),
            SetComponentProperty("thruster", "throttle", 0.0),
            SetComponentProperty("thruster", "thrust_n", 0.0),
            SetComponentProperty("thruster", "mass_flow_kg_s", 0.0),
            SetComponentProperty("thruster", "power_w", 0.0),
        )
    return (SetOperatingState(action.component_id, "standby"),)


def _validate_set_flow_rate(state: StateSnapshot, action: Action) -> str | None:
    """Validate coolant pump flow setting command."""
    _ = state
    return _validate_unit_interval(action, "target_flow_rate")


def _execute_set_flow_rate(
    context: ActionContext,
    action: Action,
) -> Sequence[StateChange]:
    """Update coolant pump target_flow_rate."""
    _ = context
    value = float(action.parameters["target_flow_rate"])
    return (SetComponentProperty("coolant_pump", "target_flow_rate", value),)


def _validate_set_output(state: StateSnapshot, action: Action) -> str | None:
    """Validate oxygen generator output setting command."""
    _ = state
    return _validate_unit_interval(action, "output_setting")


def _execute_set_output(
    context: ActionContext,
    action: Action,
) -> Sequence[StateChange]:
    """Update oxygen generator output_setting."""
    _ = context
    value = float(action.parameters["output_setting"])
    return (SetComponentProperty("o2_generator", "output_setting", value),)


def _validate_set_scrub_rate(state: StateSnapshot, action: Action) -> str | None:
    """Validate CO2 scrubber scrub_setting command."""
    _ = state
    return _validate_unit_interval(action, "scrub_setting")


def _execute_set_scrub_rate(
    context: ActionContext,
    action: Action,
) -> Sequence[StateChange]:
    """Update CO2 scrubber scrub_setting."""
    _ = context
    value = float(action.parameters["scrub_setting"])
    return (SetComponentProperty("co2_scrubber", "scrub_setting", value),)


def _validate_set_throttle(state: StateSnapshot, action: Action) -> str | None:
    """Validate thruster throttle adjustment command."""
    comp = state.components["thruster"]
    if comp.operating_state in ("faulted", "propellant_depleted"):
        return f"Thruster cannot adjust throttle in state {comp.operating_state!r}."
    return _validate_unit_interval(action, "throttle")


def _execute_set_throttle(
    context: ActionContext,
    action: Action,
) -> Sequence[StateChange]:
    """Update thruster throttle and stop firing if throttle becomes zero."""
    value = float(action.parameters["throttle"])
    if value == 0.0 and (
        context.state.components["thruster"].operating_state == "firing"
    ):
        return (
            SetOperatingState("thruster", "standby"),
            SetComponentProperty("thruster", "throttle", 0.0),
            SetComponentProperty("thruster", "thrust_n", 0.0),
            SetComponentProperty("thruster", "mass_flow_kg_s", 0.0),
            SetComponentProperty("thruster", "power_w", 0.0),
        )
    return (SetComponentProperty("thruster", "throttle", value),)


def _validate_reset_fault(state: StateSnapshot, action: Action) -> str | None:
    """Validate recoverable fault reset against thermal and electrical limits."""
    comp = state.components[action.component_id]
    if comp.operating_state != "faulted":
        return f"Component {action.component_id!r} is not faulted."
    if comp.internal_state.get("recoverable") is not True:
        return f"Fault on {action.component_id!r} is not recoverable."
    if "overtemp_limit_k" in comp.internal_state:
        limit_k = float(comp.internal_state["overtemp_limit_k"])
        if loop_temperature_k(state) >= limit_k - FAULT_RESET_COOLING_MARGIN_K:
            return "Loop temperature exceeds safe reset margin."
    if action.component_id == "power_bus":
        elec = compute_electrical_step(state, 1.0)
        if elec.total_demand_w > float(comp.properties["max_load_w"]):
            return "Electrical demand exceeds bus maximum load."
    return None


def _execute_reset_fault(
    context: ActionContext,
    action: Action,
) -> Sequence[StateChange]:
    """Clear recoverable fault code and restore safe operating state."""
    _ = context
    restored_state = "standby" if action.component_id == "thruster" else "online"
    return (
        SetOperatingState(action.component_id, restored_state),
        SetInternalState(action.component_id, "fault_code", "none"),
    )


def _validate_seal_hull_leak(state: StateSnapshot, action: Action) -> str | None:
    """Validate hull leak sealing action on habitat."""
    _ = (state, action)
    return None


def _execute_seal_hull_leak(
    context: ActionContext,
    action: Action,
) -> Sequence[StateChange]:
    """Seal any atmospheric leak on the habitat."""
    _ = (context, action)
    return (SetComponentProperty("habitat", "leak_rate_mol_s", 0.0),)


def build_odyssey_action_handlers() -> dict[str, FunctionActionHandler]:
    """Create the stateless action handlers for the Odyssey scenario."""
    return {
        "start": FunctionActionHandler(_validate_start, _execute_start),
        "stop": FunctionActionHandler(_validate_stop, _execute_stop),
        "set_flow_rate": FunctionActionHandler(
            _validate_set_flow_rate,
            _execute_set_flow_rate,
        ),
        "set_output": FunctionActionHandler(
            _validate_set_output,
            _execute_set_output,
        ),
        "set_scrub_rate": FunctionActionHandler(
            _validate_set_scrub_rate,
            _execute_set_scrub_rate,
        ),
        "set_throttle": FunctionActionHandler(
            _validate_set_throttle,
            _execute_set_throttle,
        ),
        "reset_fault": FunctionActionHandler(
            _validate_reset_fault,
            _execute_reset_fault,
        ),
        "seal_hull_leak": FunctionActionHandler(
            _validate_seal_hull_leak,
            _execute_seal_hull_leak,
        ),
    }
