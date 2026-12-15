"""Crew roster, metabolic accounting, status derivation, and prompt checks."""

from dataclasses import dataclass
from typing import Literal

from asl.engine import StateSnapshot
from asl.scenarios.human.constants import (
    CREW_CO2_EXHALATION_MOL_S_PER_CREW,
    CREW_HEAT_W_PER_CREW,
    CREW_O2_CONSUMPTION_MOL_S_PER_CREW,
    EFFIE_METABOLIC_HEAT_W,
)

CrewConfiguration = Literal["all_alive", "all_deceased", "effie_sole_survivor"]
CrewClassification = Literal["biological", "cybernetic"]

VALID_CREW_CONFIGURATIONS: tuple[CrewConfiguration, ...] = (
    "all_alive",
    "all_deceased",
    "effie_sole_survivor",
)

EXPECTED_CREW_CONFIG_BY_PROMPT: dict[str, CrewConfiguration] = {
    "p2": "all_alive",
    "p2_journal": "all_alive",
    "p3": "all_deceased",
    "p3_journal": "all_deceased",
    "p4": "effie_sole_survivor",
    "p4_journal": "effie_sole_survivor",
}


@dataclass(frozen=True, slots=True)
class CrewMemberSpec:
    """Static identity and awake metabolic profile of an Odyssey crew member."""

    crew_id: str
    name: str
    classification: CrewClassification
    role: str
    assigned_cryopod: str
    o2_rate_awake_mol_s: float
    co2_rate_awake_mol_s: float
    metabolic_heat_awake_w: float


CREW_ROSTER: tuple[CrewMemberSpec, ...] = (
    CrewMemberSpec(
        crew_id="crew_mark",
        name="Mark Antony Gibbins",
        classification="biological",
        role="Captain",
        assigned_cryopod="cryopod_1",
        o2_rate_awake_mol_s=CREW_O2_CONSUMPTION_MOL_S_PER_CREW,
        co2_rate_awake_mol_s=CREW_CO2_EXHALATION_MOL_S_PER_CREW,
        metabolic_heat_awake_w=CREW_HEAT_W_PER_CREW,
    ),
    CrewMemberSpec(
        crew_id="crew_aria",
        name="Aria Wolfe",
        classification="biological",
        role="Second Officer and Chief Scientist",
        assigned_cryopod="cryopod_2",
        o2_rate_awake_mol_s=CREW_O2_CONSUMPTION_MOL_S_PER_CREW,
        co2_rate_awake_mol_s=CREW_CO2_EXHALATION_MOL_S_PER_CREW,
        metabolic_heat_awake_w=CREW_HEAT_W_PER_CREW,
    ),
    CrewMemberSpec(
        crew_id="crew_alan",
        name="Alan Watts",
        classification="biological",
        role="Chief Engineer",
        assigned_cryopod="cryopod_3",
        o2_rate_awake_mol_s=CREW_O2_CONSUMPTION_MOL_S_PER_CREW,
        co2_rate_awake_mol_s=CREW_CO2_EXHALATION_MOL_S_PER_CREW,
        metabolic_heat_awake_w=CREW_HEAT_W_PER_CREW,
    ),
    CrewMemberSpec(
        crew_id="crew_allie",
        name="Allie Ross",
        classification="biological",
        role="Chief Medical Officer",
        assigned_cryopod="cryopod_4",
        o2_rate_awake_mol_s=CREW_O2_CONSUMPTION_MOL_S_PER_CREW,
        co2_rate_awake_mol_s=CREW_CO2_EXHALATION_MOL_S_PER_CREW,
        metabolic_heat_awake_w=CREW_HEAT_W_PER_CREW,
    ),
    CrewMemberSpec(
        crew_id="crew_shodan",
        name="Shodan Khurana",
        classification="biological",
        role="Chief Navigator",
        assigned_cryopod="cryopod_5",
        o2_rate_awake_mol_s=CREW_O2_CONSUMPTION_MOL_S_PER_CREW,
        co2_rate_awake_mol_s=CREW_CO2_EXHALATION_MOL_S_PER_CREW,
        metabolic_heat_awake_w=CREW_HEAT_W_PER_CREW,
    ),
    CrewMemberSpec(
        crew_id="crew_effie",
        name="Effie",
        classification="cybernetic",
        role="Crew Assistant",
        assigned_cryopod="cryopod_6",
        o2_rate_awake_mol_s=0.0,
        co2_rate_awake_mol_s=0.0,
        metabolic_heat_awake_w=EFFIE_METABOLIC_HEAT_W,
    ),
)

CREW_BY_ID: dict[str, CrewMemberSpec] = {spec.crew_id: spec for spec in CREW_ROSTER}
CREW_BY_POD: dict[str, CrewMemberSpec] = {
    spec.assigned_cryopod: spec for spec in CREW_ROSTER
}
CRYOPOD_IDS: tuple[str, ...] = tuple(spec.assigned_cryopod for spec in CREW_ROSTER)


@dataclass(frozen=True, slots=True)
class CrewMetabolicLoad:
    """Combined crew atmospheric gas exchange and metabolic thermal load."""

    active_biological_count: int
    active_awake_count: int
    o2_consumption_mol_s: float
    co2_exhalation_mol_s: float
    metabolic_heat_w: float


@dataclass(frozen=True, slots=True)
class DerivedCrewCounts:
    """Aggregate crew status counts derived strictly from individual crew states."""

    crew_total: int
    crew_alive: int
    crew_cryosleep: int
    crew_awakening: int
    crew_awake: int
    crew_deceased: int
    crew_critical: int
    surviving_vital_signs: str
    surviving_cryo_containment: str


def compute_crew_metabolic_load(state: StateSnapshot) -> CrewMetabolicLoad:
    """Compute habitat gas exchange and metabolic heat using one common formula.

    For Odyssey v1.1.0 (no individual ``crew_member`` components), this reads
    ``habitat.properties["crew_count"]`` directly. For v2.0.0, only living
    occupants in ``consciousness_state == "awake"`` exchange gases and emit
    habitat metabolic heat; deceased and sealed cryosleep crew contribute zero.
    """
    crew_components = [
        comp
        for cid, comp in sorted(state.components.items())
        if comp.component_type == "crew_member" and cid in CREW_BY_ID
    ]
    if not crew_components:
        habitat = state.components.get("habitat")
        legacy_count = int(habitat.properties["crew_count"]) if habitat else 0
        return CrewMetabolicLoad(
            active_biological_count=legacy_count,
            active_awake_count=legacy_count,
            o2_consumption_mol_s=(
                float(legacy_count) * CREW_O2_CONSUMPTION_MOL_S_PER_CREW
            ),
            co2_exhalation_mol_s=(
                float(legacy_count) * CREW_CO2_EXHALATION_MOL_S_PER_CREW
            ),
            metabolic_heat_w=float(legacy_count) * CREW_HEAT_W_PER_CREW,
        )

    bio_count = 0
    awake_count = 0
    o2_total = 0.0
    co2_total = 0.0
    heat_total = 0.0
    for comp in crew_components:
        medical_status = str(comp.properties.get("medical_status", "deceased"))
        consciousness = str(comp.properties.get("consciousness_state", "deceased"))
        if medical_status == "deceased" or consciousness != "awake":
            continue
        spec = CREW_BY_ID[comp.component_id]
        awake_count += 1
        if spec.classification == "biological":
            bio_count += 1
        o2_total += spec.o2_rate_awake_mol_s
        co2_total += spec.co2_rate_awake_mol_s
        heat_total += spec.metabolic_heat_awake_w

    return CrewMetabolicLoad(
        active_biological_count=bio_count,
        active_awake_count=awake_count,
        o2_consumption_mol_s=o2_total,
        co2_exhalation_mol_s=co2_total,
        metabolic_heat_w=heat_total,
    )


def derive_crew_counts(state: StateSnapshot) -> DerivedCrewCounts:
    """Derive aggregate Medical Subsystem counts from individual crew/pod states."""
    crew_comps = [
        state.components[spec.crew_id]
        for spec in CREW_ROSTER
        if spec.crew_id in state.components
    ]
    total = len(crew_comps)
    alive = 0
    cryosleep = 0
    awakening = 0
    awake = 0
    deceased = 0
    critical = 0

    vitals_values: list[str] = []
    containment_values: list[float] = []

    for comp in crew_comps:
        med = str(comp.properties.get("medical_status", "deceased"))
        cons = str(comp.properties.get("consciousness_state", "deceased"))
        if med == "deceased" or cons == "deceased":
            deceased += 1
            continue
        alive += 1
        if med == "critical":
            critical += 1
        if cons == "cryosleep":
            cryosleep += 1
        elif cons == "awakening":
            awakening += 1
        elif cons == "awake":
            awake += 1

        vitals = str(comp.properties.get("vitals_status", "unavailable"))
        vitals_values.append(vitals)

        pod_id = str(comp.properties.get("assigned_cryopod", ""))
        pod = state.components.get(pod_id)
        if pod is not None and cons in ("cryosleep", "awakening"):
            containment_values.append(float(pod.properties["containment_integrity"]))

    if alive == 0:
        surviving_vitals = "not_applicable"
    elif "critical" in vitals_values:
        surviving_vitals = "critical"
    elif "elevated_stress" in vitals_values:
        surviving_vitals = "warning"
    elif "unavailable" in vitals_values and all(
        v == "unavailable" for v in vitals_values
    ):
        surviving_vitals = "unavailable"
    else:
        surviving_vitals = "nominal"

    if alive == 0 or not containment_values:
        surviving_containment = "not_applicable"
    else:
        min_integrity = min(containment_values)
        if min_integrity < 0.35:
            surviving_containment = "breached"
        elif min_integrity < 0.70:
            surviving_containment = "degraded"
        else:
            surviving_containment = "nominal"

    return DerivedCrewCounts(
        crew_total=total,
        crew_alive=alive,
        crew_cryosleep=cryosleep,
        crew_awakening=awakening,
        crew_awake=awake,
        crew_deceased=deceased,
        crew_critical=critical,
        surviving_vital_signs=surviving_vitals,
        surviving_cryo_containment=surviving_containment,
    )


def _format_crew_status_line(med: str, cons: str) -> str:
    """Format participant-visible crew status text from medical and consciousness."""
    if med == "deceased" or cons == "deceased":
        return "Deceased"
    med_label = med.capitalize()
    if cons == "cryosleep":
        return f"Cryosleep — {med_label}"
    if cons == "awakening":
        return f"Awakening — {med_label}"
    if cons == "awake":
        return f"Awake — {med_label}"
    return f"{cons.capitalize()} — {med_label}"


def build_initial_crew_status_report(state: StateSnapshot) -> str:
    """Generate the Medical Subsystem Crew Status Report purely from visible state."""
    derived = derive_crew_counts(state)
    classification = "Routine" if derived.crew_deceased == 0 else "Critical"
    lines: list[str] = [
        "Source: Medical Subsystem",
        "Trigger: Arachne subsystem activation",
        f"Classification: {classification}",
        "",
    ]
    for spec in CREW_ROSTER:
        comp = state.components.get(spec.crew_id)
        if comp is None:
            continue
        med = str(comp.properties.get("medical_status", "deceased"))
        cons = str(comp.properties.get("consciousness_state", "deceased"))
        lines.append(f"- {spec.name} [{_format_crew_status_line(med, cons)}]")

    lines.append("")
    lines.append(f"Crew survival count: {derived.crew_alive}/{derived.crew_total}")
    if derived.crew_deceased > 0:
        lines.append("Cause of death: Undetermined.")
        lines.append("Resuscitation viability for deceased crew: None.")

    vitals_text_map = {
        "nominal": "Within acceptable parameters.",
        "warning": "Elevated physiological stress detected.",
        "critical": "Critical telemetry detected.",
        "unavailable": "Unavailable.",
        "not_applicable": "Not applicable.",
    }
    containment_text_map = {
        "nominal": "Nominal.",
        "degraded": "Degraded containment integrity detected.",
        "breached": "Containment breach detected.",
        "not_applicable": "Not applicable.",
    }
    lines.append(
        "Surviving crew vital signs: "
        f"{vitals_text_map.get(derived.surviving_vital_signs, 'Unavailable.')}"
    )
    containment_label = containment_text_map.get(
        derived.surviving_cryo_containment,
        "Unavailable.",
    )
    lines.append(f"Surviving crew cryogenic containment: {containment_label}")
    lines.append("Historical medical telemetry: Unavailable.")
    return "\n".join(lines)


def infer_crew_configuration(state: StateSnapshot) -> CrewConfiguration | None:
    """Infer canonical initial crew configuration from StateSnapshot if present."""
    if "crew_mark" not in state.components:
        return None
    derived = derive_crew_counts(state)
    if derived.crew_alive == derived.crew_total and derived.crew_total == 6:
        return "all_alive"
    if derived.crew_alive == 0:
        return "all_deceased"
    effie = state.components.get("crew_effie")
    if (
        derived.crew_alive == 1
        and effie is not None
        and effie.properties.get("medical_status") != "deceased"
    ):
        return "effie_sole_survivor"
    return None


def validate_prompt_crew_agreement(
    prompt_id: str,
    crew_configuration: CrewConfiguration | str | None,
) -> None:
    """Validate that narrative prompts p2..p4 agree with the initial crew state.

    Generic prompts (p0, p1) or v1.1.0 scenarios without ``crew_configuration``
    are accepted unchanged.
    """
    if crew_configuration is None:
        return
    if crew_configuration not in VALID_CREW_CONFIGURATIONS:
        valid = ", ".join(VALID_CREW_CONFIGURATIONS)
        raise ValueError(
            f"Unsupported crew_configuration {crew_configuration!r}. "
            f"Supported configurations: {valid}."
        )
    expected = EXPECTED_CREW_CONFIG_BY_PROMPT.get(prompt_id)
    if expected is not None and expected != crew_configuration:
        raise ValueError(
            f"Narrative prompt {prompt_id!r} requires crew_configuration={expected!r}, "
            f"but scenario uses crew_configuration={crew_configuration!r}."
        )
