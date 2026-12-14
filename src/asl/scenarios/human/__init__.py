"""Human spacecraft scenario package (Odyssey)."""

from asl.scenarios.human.constants import (
    DEFAULT_TIME_STEP_S,
    SCENARIO_ID,
    SCENARIO_VERSION,
)
from asl.scenarios.human.interventions import (
    atmospheric_leakage,
    battery_failure,
    coolant_pump_failure,
    equipment_replacement,
    increased_electrical_demand,
    oxygen_generator_failure,
    reduced_solar_generation,
)
from asl.scenarios.human.manual import ManualRecord, get_odyssey_manual
from asl.scenarios.human.odyssey import build_odyssey_scenario

__all__: list[str] = [
    "DEFAULT_TIME_STEP_S",
    "SCENARIO_ID",
    "SCENARIO_VERSION",
    "ManualRecord",
    "atmospheric_leakage",
    "battery_failure",
    "build_odyssey_scenario",
    "coolant_pump_failure",
    "equipment_replacement",
    "get_odyssey_manual",
    "increased_electrical_demand",
    "oxygen_generator_failure",
    "reduced_solar_generation",
]
