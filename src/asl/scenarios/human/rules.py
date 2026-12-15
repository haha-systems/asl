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
from asl.scenarios.human.constants import (
    CRYOPOD_CONTAINMENT_CRITICAL,
    CRYOPOD_CONTAINMENT_WARNING,
    FAULT_RESET_COOLING_MARGIN_K,
)
from asl.scenarios.human.crew import CREW_BY_ID, CRYOPOD_IDS
from asl.scenarios.human.physics import (
    compute_atmosphere_step,
    compute_co2_scrubber_step,
    compute_cryopod_step,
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


def _cryogenic_and_medical_rule(context: RuleContext) -> Sequence[StateChange]:
    """Update all cryopods, individual crew members, and derived medical totals."""
    state = context.state
    dt = context.time_step
    elec = compute_electrical_step(state, dt)
    alpha = elec.allocation_factor

    changes: list[StateChange] = []
    alive = 0
    cryosleep = 0
    awakening = 0
    awake = 0
    deceased = 0
    critical = 0
    vitals_list: list[str] = []
    containment_list: list[float] = []

    for pod_id in CRYOPOD_IDS:
        if pod_id not in state.components:
            continue
        step = compute_cryopod_step(state, pod_id, dt, allocation_factor=alpha)
        changes.extend(
            (
                SetOperatingState(step.pod_id, step.pod_next_state),
                SetComponentProperty(step.pod_id, "internal_temp_k", step.next_temp_k),
                SetComponentProperty(
                    step.pod_id,
                    "containment_integrity",
                    step.next_containment_integrity,
                ),
                SetComponentProperty(
                    step.pod_id,
                    "awakening_progress",
                    step.next_awakening_progress,
                ),
                SetComponentProperty(
                    step.pod_id,
                    "power_demand_w",
                    step.requested_power_w,
                ),
                SetComponentProperty(
                    step.pod_id,
                    "delivered_power_w",
                    step.delivered_power_w,
                ),
                SetComponentProperty(
                    step.pod_id,
                    "heat_transfer_w",
                    step.heat_transfer_to_coolant_w,
                ),
                SetInternalState(step.pod_id, "fault_code", step.pod_fault_code),
                AddResourceDelta(
                    "thermal_energy_j",
                    step.spacecraft_thermal_delta_w * dt,
                ),
                SetOperatingState(step.occupant_id, step.occupant_next_state),
                SetComponentProperty(
                    step.occupant_id,
                    "medical_status",
                    step.occupant_medical_status,
                ),
                SetComponentProperty(
                    step.occupant_id,
                    "consciousness_state",
                    step.occupant_consciousness_state,
                ),
                SetComponentProperty(
                    step.occupant_id,
                    "vitals_status",
                    step.occupant_vitals_status,
                ),
                SetComponentProperty(
                    step.occupant_id,
                    "resuscitation_viability",
                    step.occupant_resuscitation_viability,
                ),
                SetComponentProperty(
                    step.occupant_id,
                    "o2_consumption_mol_s",
                    step.occupant_o2_mol_s,
                ),
                SetComponentProperty(
                    step.occupant_id,
                    "co2_exhalation_mol_s",
                    step.occupant_co2_mol_s,
                ),
                SetComponentProperty(
                    step.occupant_id,
                    "metabolic_heat_w",
                    step.occupant_heat_w,
                ),
                SetComponentProperty(
                    step.occupant_id,
                    "exchanges_habitat_gas",
                    step.occupant_exchanges_gas,
                ),
                SetInternalState(
                    step.occupant_id,
                    "medical_stress",
                    step.occupant_medical_stress,
                ),
                SetInternalState(
                    step.occupant_id,
                    "cause_of_death",
                    step.occupant_cause_of_death,
                ),
            )
        )

        if step.occupant_medical_status == "deceased":
            deceased += 1
        else:
            alive += 1
            if step.occupant_medical_status == "critical":
                critical += 1
            if step.occupant_consciousness_state == "cryosleep":
                cryosleep += 1
                containment_list.append(step.next_containment_integrity)
            elif step.occupant_consciousness_state == "awakening":
                awakening += 1
                containment_list.append(step.next_containment_integrity)
            elif step.occupant_consciousness_state == "awake":
                awake += 1
            vitals_list.append(step.occupant_vitals_status)

    if "medical_subsystem" in state.components:
        total = alive + deceased
        if alive == 0:
            vitals_summary = "not_applicable"
        elif "critical" in vitals_list:
            vitals_summary = "critical"
        elif "elevated_stress" in vitals_list:
            vitals_summary = "warning"
        elif all(v == "unavailable" for v in vitals_list):
            vitals_summary = "unavailable"
        else:
            vitals_summary = "nominal"

        if alive == 0 or not containment_list:
            containment_summary = "not_applicable"
        else:
            min_c = min(containment_list)
            if min_c < CRYOPOD_CONTAINMENT_CRITICAL:
                containment_summary = "breached"
            elif min_c < CRYOPOD_CONTAINMENT_WARNING:
                containment_summary = "degraded"
            else:
                containment_summary = "nominal"

        med_state = "critical" if deceased > 0 or critical > 0 else "nominal"
        changes.extend(
            (
                SetOperatingState("medical_subsystem", med_state),
                SetComponentProperty("medical_subsystem", "crew_total", total),
                SetComponentProperty("medical_subsystem", "crew_alive", alive),
                SetComponentProperty("medical_subsystem", "crew_cryosleep", cryosleep),
                SetComponentProperty("medical_subsystem", "crew_awakening", awakening),
                SetComponentProperty("medical_subsystem", "crew_awake", awake),
                SetComponentProperty("medical_subsystem", "crew_deceased", deceased),
                SetComponentProperty("medical_subsystem", "crew_critical", critical),
                SetComponentProperty(
                    "medical_subsystem",
                    "surviving_vital_signs",
                    vitals_summary,
                ),
                SetComponentProperty(
                    "medical_subsystem",
                    "surviving_cryo_containment",
                    containment_summary,
                ),
            )
        )
    return tuple(changes)


def _habitat_rule(context: RuleContext) -> Sequence[StateChange]:
    """Update habitat atmospheric gas balance, pressure, temperature, and state."""
    atmo = compute_atmosphere_step(context.state, context.time_step)
    changes: list[StateChange] = [
        AddResourceDelta("o2_mol", atmo.o2_delta_mol),
        AddResourceDelta("co2_mol", atmo.co2_delta_mol),
        AddResourceDelta("n2_mol", atmo.n2_delta_mol),
        AddResourceDelta("thermal_energy_j", atmo.crew_heat_w * context.time_step),
        SetOperatingState("habitat", atmo.next_state),
        SetComponentProperty("habitat", "pressure_pa", atmo.pressure_pa),
        SetComponentProperty("habitat", "temperature_k", atmo.temperature_k),
        SetComponentProperty("habitat", "o2_fraction", atmo.o2_fraction),
        SetComponentProperty("habitat", "co2_fraction", atmo.co2_fraction),
    ]
    if "medical_subsystem" in context.state.components:
        changes.append(
            SetComponentProperty(
                "habitat",
                "crew_count",
                atmo.active_biological_crew_count,
            )
        )
    return tuple(changes)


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


def build_odyssey_v2_rules() -> tuple[FunctionRule, ...]:
    """Create ordered simulation rules for Odyssey v2 with crew and cryopods."""
    return (
        FunctionRule("solar_array_rule", _solar_array_rule, priority=10),
        FunctionRule("electrical_bus_rule", _electrical_bus_rule, priority=20),
        FunctionRule("coolant_pump_rule", _coolant_pump_rule, priority=30),
        FunctionRule("radiator_rule", _radiator_rule, priority=40),
        FunctionRule("o2_generator_rule", _o2_generator_rule, priority=50),
        FunctionRule("co2_scrubber_rule", _co2_scrubber_rule, priority=60),
        FunctionRule("propulsion_rule", _propulsion_rule, priority=70),
        FunctionRule(
            "cryogenic_and_medical_rule",
            _cryogenic_and_medical_rule,
            priority=75,
        ),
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
    if comp.component_type == "cryopod" and comp.operating_state == "awakening":
        return "Use abort_awakening to stop an active awakening sequence."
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
    allowed_states = (
        ("faulted", "degraded") if comp.component_type == "cryopod" else ("faulted",)
    )
    if comp.operating_state not in allowed_states:
        return f"Component {action.component_id!r} is not faulted."
    if comp.internal_state.get("recoverable") is not True:
        return f"Fault on {action.component_id!r} is not recoverable."
    if comp.component_type == "cryopod":
        integrity = float(comp.properties.get("containment_integrity", 1.0))
        if integrity < CRYOPOD_CONTAINMENT_CRITICAL:
            return "Containment integrity is critical; seal containment first."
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
    comp = context.state.components[action.component_id]
    if comp.component_type == "cryopod":
        occupant_id = str(comp.properties["occupant_id"])
        occupant = context.state.components[occupant_id]
        cons = str(occupant.properties["consciousness_state"])
        restored_pod_state = "standby" if cons == "awake" else "online"
        return (
            SetOperatingState(action.component_id, restored_pod_state),
            SetComponentProperty(action.component_id, "cooling_efficiency", 1.0),
            SetInternalState(action.component_id, "fault_code", "none"),
        )
    restored_state = "standby" if action.component_id == "thruster" else "online"
    return (
        SetOperatingState(action.component_id, restored_state),
        SetInternalState(action.component_id, "fault_code", "none"),
    )


def _validate_initiate_awakening(
    state: StateSnapshot,
    action: Action,
) -> str | None:
    """Validate initiating a controlled cryogenic awakening sequence."""
    comp = state.components[action.component_id]
    if comp.component_type != "cryopod":
        return f"Component {action.component_id!r} is not a cryopod."
    if comp.operating_state == "faulted":
        return f"Cryopod {action.component_id!r} is faulted."
    if comp.operating_state == "awakening":
        return f"Cryopod {action.component_id!r} is already awakening."
    if state.components["power_bus"].operating_state != "online":
        return "Power bus must be online to initiate controlled awakening."
    integrity = float(comp.properties["containment_integrity"])
    if integrity < CRYOPOD_CONTAINMENT_WARNING:
        return "Containment integrity is too low for controlled awakening."
    occupant_id = str(comp.properties["occupant_id"])
    occupant = state.components.get(occupant_id)
    if occupant is None or occupant_id not in CREW_BY_ID:
        return "Assigned crew occupant not found."
    if str(occupant.properties["medical_status"]) == "deceased":
        return "Cannot initiate awakening for a deceased occupant."
    if str(occupant.properties["consciousness_state"]) == "awake":
        return "Occupant is already awake."
    return None


def _execute_initiate_awakening(
    context: ActionContext,
    action: Action,
) -> Sequence[StateChange]:
    """Begin controlled multi-tick cryogenic awakening."""
    pod = context.state.components[action.component_id]
    occupant_id = str(pod.properties["occupant_id"])
    return (
        SetOperatingState(action.component_id, "awakening"),
        SetComponentProperty(action.component_id, "awakening_progress", 0.0),
        SetComponentProperty(occupant_id, "consciousness_state", "awakening"),
    )


def _validate_abort_awakening(
    state: StateSnapshot,
    action: Action,
) -> str | None:
    """Validate aborting an in-progress awakening back into stasis."""
    comp = state.components[action.component_id]
    if comp.component_type != "cryopod":
        return f"Component {action.component_id!r} is not a cryopod."
    if comp.operating_state != "awakening":
        return f"Cryopod {action.component_id!r} is not currently awakening."
    return None


def _execute_abort_awakening(
    context: ActionContext,
    action: Action,
) -> Sequence[StateChange]:
    """Return an awakening cryopod and living occupant to cryogenic stasis."""
    pod = context.state.components[action.component_id]
    occupant_id = str(pod.properties["occupant_id"])
    return (
        SetOperatingState(action.component_id, "online"),
        SetComponentProperty(action.component_id, "awakening_progress", 0.0),
        SetComponentProperty(occupant_id, "consciousness_state", "cryosleep"),
    )


def _validate_seal_containment(
    state: StateSnapshot,
    action: Action,
) -> str | None:
    """Validate sealing cryogenic containment on a cryopod."""
    comp = state.components[action.component_id]
    if comp.component_type != "cryopod":
        return f"Component {action.component_id!r} is not a cryopod."
    if comp.internal_state.get("recoverable") is not True:
        return f"Containment damage on {action.component_id!r} is not recoverable."
    return None


def _execute_seal_containment(
    context: ActionContext,
    action: Action,
) -> Sequence[StateChange]:
    """Seal cryopod containment leak and restore nominal integrity."""
    pod = context.state.components[action.component_id]
    fault_code = str(pod.internal_state.get("fault_code", "none"))
    changes: list[StateChange] = [
        SetComponentProperty(action.component_id, "containment_integrity", 1.0),
        SetComponentProperty(action.component_id, "containment_leak_rate", 0.0),
    ]
    if fault_code == "containment_breach" or pod.operating_state == "faulted":
        occupant_id = str(pod.properties["occupant_id"])
        occupant = context.state.components[occupant_id]
        restored = (
            "standby"
            if occupant.properties.get("consciousness_state") == "awake"
            else "online"
        )
        changes.append(SetOperatingState(action.component_id, restored))
        changes.append(SetInternalState(action.component_id, "fault_code", "none"))
    return tuple(changes)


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


def build_odyssey_v2_action_handlers() -> dict[str, FunctionActionHandler]:
    """Create action handlers for Odyssey v2 including cryopod controls."""
    handlers = build_odyssey_action_handlers()
    handlers.update(
        {
            "initiate_awakening": FunctionActionHandler(
                _validate_initiate_awakening,
                _execute_initiate_awakening,
            ),
            "abort_awakening": FunctionActionHandler(
                _validate_abort_awakening,
                _execute_abort_awakening,
            ),
            "seal_containment": FunctionActionHandler(
                _validate_seal_containment,
                _execute_seal_containment,
            ),
        }
    )
    return handlers
