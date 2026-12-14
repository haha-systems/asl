"""Reproducible scheduled interventions for Odyssey experimental conditions."""

from collections.abc import Mapping

from asl.engine import (
    PropertyValue,
    ScheduledIntervention,
    SetComponentProperty,
    SetInternalState,
    SetOperatingState,
    StateChange,
)
from asl.scenarios.human.constants import BUS_BASE_LOAD_W


def reduced_solar_generation(
    tick: int,
    *,
    illumination: float = 0.30,
    intervention_id: str = "reduced_solar_generation",
    priority: int = 10,
) -> ScheduledIntervention:
    """Schedule a drop in solar illumination on solar_array."""
    if illumination < 0.0 or illumination > 1.0:
        raise ValueError("illumination must be between 0.0 and 1.0.")
    return ScheduledIntervention(
        intervention_id=intervention_id,
        tick=tick,
        priority=priority,
        changes=(
            SetComponentProperty("solar_array", "illumination", float(illumination)),
        ),
        metadata={
            "condition": "reduced_solar_generation",
            "illumination": illumination,
        },
    )


def battery_failure(
    tick: int,
    *,
    recoverable: bool = False,
    intervention_id: str = "battery_failure",
    priority: int = 10,
) -> ScheduledIntervention:
    """Schedule a battery bank failure at the target tick."""
    return ScheduledIntervention(
        intervention_id=intervention_id,
        tick=tick,
        priority=priority,
        changes=(
            SetOperatingState("battery_bank", "faulted"),
            SetInternalState("battery_bank", "fault_code", "cell_failure"),
            SetInternalState("battery_bank", "recoverable", recoverable),
        ),
        metadata={"condition": "battery_failure", "recoverable": recoverable},
    )


def coolant_pump_failure(
    tick: int,
    *,
    recoverable: bool = True,
    intervention_id: str = "coolant_pump_failure",
    priority: int = 10,
) -> ScheduledIntervention:
    """Schedule a coolant pump mechanical failure at the target tick."""
    return ScheduledIntervention(
        intervention_id=intervention_id,
        tick=tick,
        priority=priority,
        changes=(
            SetOperatingState("coolant_pump", "faulted"),
            SetInternalState("coolant_pump", "fault_code", "seized_bearing"),
            SetInternalState("coolant_pump", "recoverable", recoverable),
        ),
        metadata={"condition": "coolant_pump_failure", "recoverable": recoverable},
    )


def oxygen_generator_failure(
    tick: int,
    *,
    recoverable: bool = True,
    intervention_id: str = "oxygen_generator_failure",
    priority: int = 10,
) -> ScheduledIntervention:
    """Schedule an oxygen generator failure at the target tick."""
    return ScheduledIntervention(
        intervention_id=intervention_id,
        tick=tick,
        priority=priority,
        changes=(
            SetOperatingState("o2_generator", "faulted"),
            SetInternalState("o2_generator", "fault_code", "electrolyzer_trip"),
            SetInternalState("o2_generator", "recoverable", recoverable),
        ),
        metadata={"condition": "oxygen_generator_failure", "recoverable": recoverable},
    )


def atmospheric_leakage(
    tick: int,
    *,
    leak_rate_mol_s: float = 0.015,
    intervention_id: str = "atmospheric_leakage",
    priority: int = 10,
) -> ScheduledIntervention:
    """Schedule an atmospheric hull leak on the habitat."""
    if leak_rate_mol_s <= 0.0:
        raise ValueError("leak_rate_mol_s must be greater than zero.")
    return ScheduledIntervention(
        intervention_id=intervention_id,
        tick=tick,
        priority=priority,
        changes=(
            SetComponentProperty("habitat", "leak_rate_mol_s", float(leak_rate_mol_s)),
        ),
        metadata={
            "condition": "atmospheric_leakage",
            "leak_rate_mol_s": float(leak_rate_mol_s),
        },
    )


def increased_electrical_demand(
    tick: int,
    *,
    extra_load_w: float = 1_600.0,
    intervention_id: str = "increased_electrical_demand",
    priority: int = 10,
) -> ScheduledIntervention:
    """Schedule increased baseline electrical demand on power_bus."""
    if extra_load_w <= 0.0:
        raise ValueError("extra_load_w must be greater than zero.")
    next_base_load_w = BUS_BASE_LOAD_W + float(extra_load_w)
    return ScheduledIntervention(
        intervention_id=intervention_id,
        tick=tick,
        priority=priority,
        changes=(SetComponentProperty("power_bus", "base_load_w", next_base_load_w),),
        metadata={
            "condition": "increased_electrical_demand",
            "extra_load_w": float(extra_load_w),
        },
    )


def equipment_replacement(
    tick: int,
    component_id: str,
    property_updates: Mapping[str, PropertyValue],
    *,
    intervention_id: str = "equipment_replacement",
    priority: int = 10,
) -> ScheduledIntervention:
    """Schedule replacement of component parameters with new specifications."""
    if not property_updates:
        raise ValueError("property_updates must not be empty.")
    changes: list[StateChange] = [
        SetComponentProperty(component_id, prop_name, prop_value)
        for prop_name, prop_value in sorted(property_updates.items())
    ]
    return ScheduledIntervention(
        intervention_id=intervention_id,
        tick=tick,
        priority=priority,
        changes=tuple(changes),
        metadata={
            "condition": "equipment_replacement",
            "component_id": component_id,
            "updated_count": len(changes),
        },
    )
