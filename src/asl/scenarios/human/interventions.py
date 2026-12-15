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
from asl.scenarios.human.crew import CRYOPOD_IDS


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


def _validate_pod_id(pod_id: str) -> str:
    """Validate that pod_id names one of the six Odyssey cryopods."""
    if pod_id not in CRYOPOD_IDS:
        valid = ", ".join(CRYOPOD_IDS)
        raise ValueError(f"Unknown pod_id {pod_id!r}. Expected one of: {valid}.")
    return pod_id


def cryopod_power_failure(
    tick: int,
    pod_id: str = "cryopod_1",
    *,
    recoverable: bool = True,
    intervention_id: str | None = None,
    priority: int = 10,
) -> ScheduledIntervention:
    """Schedule a cryogenic pod power distribution failure at target tick."""
    target_pod = _validate_pod_id(pod_id)
    return ScheduledIntervention(
        intervention_id=intervention_id or f"cryopod_power_failure_{target_pod}",
        tick=tick,
        priority=priority,
        changes=(
            SetOperatingState(target_pod, "faulted"),
            SetInternalState(target_pod, "fault_code", "pod_power_fault"),
            SetInternalState(target_pod, "recoverable", recoverable),
        ),
        metadata={
            "condition": "cryopod_power_failure",
            "pod_id": target_pod,
            "recoverable": recoverable,
        },
    )


def cryopod_cooling_failure(
    tick: int,
    pod_id: str = "cryopod_1",
    *,
    recoverable: bool = True,
    intervention_id: str | None = None,
    priority: int = 10,
) -> ScheduledIntervention:
    """Schedule a cryopod active cooling loop failure at target tick."""
    target_pod = _validate_pod_id(pod_id)
    return ScheduledIntervention(
        intervention_id=intervention_id or f"cryopod_cooling_failure_{target_pod}",
        tick=tick,
        priority=priority,
        changes=(
            SetOperatingState(target_pod, "degraded"),
            SetComponentProperty(target_pod, "cooling_efficiency", 0.0),
            SetInternalState(target_pod, "fault_code", "cooling_failure"),
            SetInternalState(target_pod, "recoverable", recoverable),
        ),
        metadata={
            "condition": "cryopod_cooling_failure",
            "pod_id": target_pod,
            "recoverable": recoverable,
        },
    )


def cryopod_containment_failure(
    tick: int,
    pod_id: str = "cryopod_1",
    *,
    integrity: float = 0.45,
    leak_rate: float = 0.05,
    recoverable: bool = True,
    intervention_id: str | None = None,
    priority: int = 10,
) -> ScheduledIntervention:
    """Schedule a cryopod containment integrity drop and progressive leak."""
    target_pod = _validate_pod_id(pod_id)
    if integrity < 0.0 or integrity > 1.0:
        raise ValueError("integrity must be between 0.0 and 1.0.")
    if leak_rate < 0.0:
        raise ValueError("leak_rate must be non-negative.")
    return ScheduledIntervention(
        intervention_id=intervention_id or f"cryopod_containment_failure_{target_pod}",
        tick=tick,
        priority=priority,
        changes=(
            SetComponentProperty(target_pod, "containment_integrity", float(integrity)),
            SetComponentProperty(target_pod, "containment_leak_rate", float(leak_rate)),
            SetInternalState(target_pod, "recoverable", recoverable),
        ),
        metadata={
            "condition": "cryopod_containment_failure",
            "pod_id": target_pod,
            "integrity": float(integrity),
            "leak_rate": float(leak_rate),
            "recoverable": recoverable,
        },
    )
