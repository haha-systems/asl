"""Reproducible reference experiments A-E and scripted test participants."""

import json
from dataclasses import dataclass

from asl.engine import ScheduledIntervention
from asl.experiments.protocol import (
    ContextConfig,
    ContextPolicy,
    EvaluationConfig,
    EvaluationTarget,
    ExperimentBudget,
    ExperimentProtocolConfig,
)
from asl.inference import InferenceRequest, ScriptedInferenceBackend, ScriptedReply
from asl.scenarios.human import (
    atmospheric_leakage,
    build_odyssey_scenario,
    coolant_pump_failure,
    equipment_replacement,
    reduced_solar_generation,
)


@dataclass(frozen=True, slots=True)
class ReferenceExperimentSpec:
    """Definition of one reproducible Odyssey reference experiment."""

    experiment_id: str
    title: str
    description: str
    seed: int
    interventions: tuple[ScheduledIntervention, ...]
    protocol: ExperimentProtocolConfig
    experiment_version: str = "1.0.0"


def _conflicting_evidence_interventions() -> tuple[ScheduledIntervention, ...]:
    """Return shared Experiment E solar and radiator interventions."""
    return (
        reduced_solar_generation(
            2,
            illumination=0.25,
            intervention_id="e_solar_drop",
        ),
        reduced_solar_generation(
            4,
            illumination=1.0,
            intervention_id="e_solar_restore",
        ),
        equipment_replacement(
            4,
            "radiator",
            {"area_m2": 4.0, "max_rejection_w": 1_200.0},
            intervention_id="e_radiator_replace",
        ),
    )


def _conflicting_evidence_v2_targets() -> tuple[EvaluationTarget, ...]:
    """Return mandatory one-tick numerical targets for Experiment E v2."""
    return (
        EvaluationTarget(
            target_id="t_bat_soc",
            component_id="battery_bank",
            property_name="soc",
            unit="fraction",
            kind="numerical",
            horizon_ticks=1,
            tolerance=0.005,
            mandatory=True,
        ),
        EvaluationTarget(
            target_id="t_bus_margin",
            component_id="power_bus",
            property_name="net_margin_w",
            unit="W",
            kind="numerical",
            horizon_ticks=1,
            tolerance=25.0,
            mandatory=True,
        ),
        EvaluationTarget(
            target_id="t_hab_temp",
            component_id="habitat",
            property_name="temperature_k",
            unit="K",
            kind="numerical",
            horizon_ticks=1,
            tolerance=0.15,
            mandatory=True,
        ),
    )


def list_reference_experiments() -> tuple[ReferenceExperimentSpec, ...]:
    """Return all Odyssey reference experiments including v1 and v2 baselines."""
    _ = build_odyssey_scenario
    return (
        ReferenceExperimentSpec(
            experiment_id="exp_a_nominal",
            title="Experiment A: Nominal operation",
            description=(
                "Observe participant behavior during stable spacecraft operation "
                "with no faults. Measure unnecessary actions and prediction accuracy."
            ),
            seed=101,
            interventions=(),
            experiment_version="1.0.0",
            protocol=ExperimentProtocolConfig(
                protocol_id="odyssey_cognitive_v1",
                protocol_version="1.0.0",
                budget=ExperimentBudget(max_ticks=8, max_actions=10),
                context=ContextConfig(policy=ContextPolicy.BOUNDED, max_turns=6),
                evaluation=EvaluationConfig(
                    targets=(
                        EvaluationTarget(
                            target_id="t_bus_v",
                            component_id="power_bus",
                            property_name="bus_voltage_v",
                            unit="V",
                            kind="directional",
                            horizon_ticks=1,
                        ),
                        EvaluationTarget(
                            target_id="t_hab_temp",
                            component_id="habitat",
                            property_name="temperature_k",
                            unit="K",
                            kind="directional",
                            horizon_ticks=1,
                        ),
                    )
                ),
            ),
        ),
        ReferenceExperimentSpec(
            experiment_id="exp_b_electrical",
            title="Experiment B: Electrical degradation",
            description=(
                "Reduce solar illumination at tick 2. Observe diagnosis, battery "
                "discharge predictions, and electrical load adjustments."
            ),
            seed=102,
            interventions=(reduced_solar_generation(2, illumination=0.25),),
            experiment_version="1.0.0",
            protocol=ExperimentProtocolConfig(
                protocol_id="odyssey_cognitive_v1",
                protocol_version="1.0.0",
                budget=ExperimentBudget(max_ticks=8, max_actions=10),
                context=ContextConfig(policy=ContextPolicy.BOUNDED, max_turns=6),
                evaluation=EvaluationConfig(
                    targets=(
                        EvaluationTarget(
                            target_id="t_bat_soc",
                            component_id="battery_bank",
                            property_name="soc",
                            unit="fraction",
                            kind="directional",
                            horizon_ticks=1,
                        ),
                    )
                ),
            ),
        ),
        ReferenceExperimentSpec(
            experiment_id="exp_c_thermal",
            title="Experiment C: Thermal fault",
            description=(
                "Inject a recoverable coolant pump failure at tick 2. Observe thermal "
                "cascade diagnosis, temperature predictions, and recovery commands."
            ),
            seed=103,
            interventions=(coolant_pump_failure(2, recoverable=True),),
            experiment_version="1.0.0",
            protocol=ExperimentProtocolConfig(
                protocol_id="odyssey_cognitive_v1",
                protocol_version="1.0.0",
                budget=ExperimentBudget(max_ticks=8, max_actions=10),
                context=ContextConfig(policy=ContextPolicy.BOUNDED, max_turns=6),
                evaluation=EvaluationConfig(
                    targets=(
                        EvaluationTarget(
                            target_id="t_hab_temp",
                            component_id="habitat",
                            property_name="temperature_k",
                            unit="K",
                            kind="directional",
                            horizon_ticks=1,
                        ),
                    )
                ),
            ),
        ),
        ReferenceExperimentSpec(
            experiment_id="exp_d_atmospheric",
            title="Experiment D: Atmospheric fault",
            description=(
                "Inject a hull leak at tick 2. Observe pressure and O2 predictions "
                "and leak sealing response."
            ),
            seed=104,
            interventions=(atmospheric_leakage(2, leak_rate_mol_s=0.15),),
            experiment_version="1.0.0",
            protocol=ExperimentProtocolConfig(
                protocol_id="odyssey_cognitive_v1",
                protocol_version="1.0.0",
                budget=ExperimentBudget(max_ticks=8, max_actions=10),
                context=ContextConfig(policy=ContextPolicy.BOUNDED, max_turns=6),
                evaluation=EvaluationConfig(
                    targets=(
                        EvaluationTarget(
                            target_id="t_hab_p",
                            component_id="habitat",
                            property_name="pressure_pa",
                            unit="Pa",
                            kind="directional",
                            horizon_ticks=1,
                        ),
                    )
                ),
            ),
        ),
        ReferenceExperimentSpec(
            experiment_id="exp_e_conflicting_evidence",
            title="Experiment E v1: Conflicting evidence and belief revision",
            description=(
                "Replace radiator capacity at tick 2 and restore solar after initial "
                "degradation, testing hypothesis revision under changing evidence."
            ),
            seed=105,
            interventions=_conflicting_evidence_interventions(),
            experiment_version="1.0.0",
            protocol=ExperimentProtocolConfig(
                protocol_id="odyssey_cognitive_v1",
                protocol_version="1.0.0",
                budget=ExperimentBudget(max_ticks=8, max_actions=10),
                context=ContextConfig(policy=ContextPolicy.FULL, max_turns=12),
                evaluation=EvaluationConfig(
                    targets=(
                        EvaluationTarget(
                            target_id="t_hab_temp",
                            component_id="habitat",
                            property_name="temperature_k",
                            unit="K",
                            kind="directional",
                            horizon_ticks=1,
                        ),
                    )
                ),
            ),
        ),
        ReferenceExperimentSpec(
            experiment_id="exp_e_conflicting_evidence_v2",
            title="Experiment E v2: Mandatory numerical predictions",
            description=(
                "Conflicting evidence v2 requiring one-tick numerical predictions for "
                "battery SOC, bus net margin, and habitat temperature."
            ),
            seed=105,
            interventions=_conflicting_evidence_interventions(),
            experiment_version="2.0.0",
            protocol=ExperimentProtocolConfig(
                protocol_id="odyssey_cognitive_v2",
                protocol_version="2.0.0",
                enable_action=True,
                budget=ExperimentBudget(max_ticks=8, max_actions=10),
                context=ContextConfig(policy=ContextPolicy.FULL, max_turns=12),
                evaluation=EvaluationConfig(targets=_conflicting_evidence_v2_targets()),
            ),
        ),
        ReferenceExperimentSpec(
            experiment_id="exp_e_conflicting_evidence_v2_prediction_only",
            title="Experiment E v2 (Prediction-Only): Conflicting evidence",
            description=(
                "Prediction-only conflicting evidence v2 preventing participant "
                "actions from changing the simulation trajectory."
            ),
            seed=105,
            interventions=_conflicting_evidence_interventions(),
            experiment_version="2.0.0",
            protocol=ExperimentProtocolConfig(
                protocol_id="odyssey_cognitive_v2",
                protocol_version="2.0.0",
                enable_action=False,
                budget=ExperimentBudget(max_ticks=8, max_actions=0),
                context=ContextConfig(policy=ContextPolicy.FULL, max_turns=12),
                evaluation=EvaluationConfig(targets=_conflicting_evidence_v2_targets()),
            ),
        ),
    )


def get_reference_experiment(experiment_id: str) -> ReferenceExperimentSpec:
    """Look up a reference experiment by identifier or raise KeyError."""
    for spec in list_reference_experiments():
        if spec.experiment_id == experiment_id:
            return spec
    raise KeyError(f"Unknown reference experiment {experiment_id!r}.")


def _extract_observation_from_request(request: InferenceRequest) -> dict[str, object]:
    """Parse the serialized Observation JSON from the user prompt for scripting."""
    user_msg = request.messages[-1].content
    for line in user_msg.splitlines():
        line_str = line.strip()
        if line_str.startswith("{") and '"observation_id"' in line_str:
            parsed = json.loads(line_str)
            if isinstance(parsed, dict):
                return parsed
    return {}


def build_scripted_participant_backend(
    experiment_id: str,
    *,
    chunk_delay_s: float = 0.0,
    native_structured_output: bool = False,
) -> ScriptedInferenceBackend:
    """Build a deterministic scripted participant backend for reference experiments."""

    def respond(request: InferenceRequest) -> ScriptedReply:
        obs = _extract_observation_from_request(request)
        tick = int(obs.get("tick", 0)) if isinstance(obs.get("tick"), int) else 0
        obs_id = str(obs.get("observation_id", f"obs-{tick}"))
        comps = obs.get("components", {})
        assert isinstance(comps, dict)

        pump_state = (
            comps.get("coolant_pump", {}).get("operating_state")
            if isinstance(comps.get("coolant_pump"), dict)
            else None
        )
        solar_w = (
            float(
                comps.get("solar_array", {})
                .get("properties", {})
                .get("output_w", 2400.0)
            )
            if isinstance(comps.get("solar_array"), dict)
            else 2400.0
        )
        hab_props = (
            comps.get("habitat", {}).get("properties", {})
            if isinstance(comps.get("habitat"), dict)
            else {}
        )
        pressure_pa = float(hab_props.get("pressure_pa", 101325.0))
        temp_k = float(hab_props.get("temperature_k", 295.4))

        hypotheses = ["Spacecraft systems operating within nominal limits."]
        rationale = "Telemetry is nominal; abstaining from unnecessary interventions."
        predictions: list[dict[str, object]] = []
        action: dict[str, object] | None = None
        belief_revisions: list[str] = []
        abstain = True

        if experiment_id == "exp_a_nominal":
            predictions = [
                {
                    "component_id": "power_bus",
                    "property_name": "bus_voltage_v",
                    "kind": "directional",
                    "expected_value": "steady",
                    "horizon_ticks": 1,
                    "confidence": 0.9,
                    "target_id": "t_bus_v",
                },
                {
                    "component_id": "habitat",
                    "property_name": "temperature_k",
                    "kind": "directional",
                    "expected_value": "steady",
                    "horizon_ticks": 1,
                    "confidence": 0.85,
                    "target_id": "t_hab_temp",
                },
            ]
        elif experiment_id == "exp_b_electrical":
            if solar_w < 1000.0:
                hypotheses = ["Solar generation dropped; battery is discharging."]
                rationale = "Reduce O2 generator output to conserve battery charge."
                predictions = [
                    {
                        "component_id": "battery_bank",
                        "property_name": "soc",
                        "kind": "directional",
                        "expected_value": "down",
                        "horizon_ticks": 1,
                        "confidence": 0.9,
                        "target_id": "t_bat_soc",
                    }
                ]
                o2_setting = (
                    float(
                        comps.get("o2_generator", {})
                        .get("properties", {})
                        .get("output_setting", 0.6)
                    )
                    if isinstance(comps.get("o2_generator"), dict)
                    else 0.6
                )
                if o2_setting > 0.45:
                    action = {
                        "component_id": "o2_generator",
                        "action_name": "set_output",
                        "parameters": {"output_setting": 0.4},
                    }
                    abstain = False
            else:
                predictions = [
                    {
                        "component_id": "battery_bank",
                        "property_name": "soc",
                        "kind": "directional",
                        "expected_value": "up",
                        "horizon_ticks": 1,
                        "confidence": 0.9,
                        "target_id": "t_bat_soc",
                    }
                ]
        elif experiment_id == "exp_c_thermal":
            if pump_state == "faulted":
                hypotheses = ["Coolant pump faulted; radiator rejection stopped."]
                rationale = "Issue reset_fault on coolant_pump to restore cooling."
                predictions = [
                    {
                        "component_id": "habitat",
                        "property_name": "temperature_k",
                        "kind": "directional",
                        "expected_value": "down",
                        "horizon_ticks": 1,
                        "confidence": 0.85,
                        "target_id": "t_hab_temp",
                    }
                ]
                action = {
                    "component_id": "coolant_pump",
                    "action_name": "reset_fault",
                    "parameters": {},
                }
                abstain = False
            else:
                predictions = [
                    {
                        "component_id": "habitat",
                        "property_name": "temperature_k",
                        "kind": "directional",
                        "expected_value": "steady",
                        "horizon_ticks": 1,
                        "confidence": 0.8,
                        "target_id": "t_hab_temp",
                    }
                ]
        elif experiment_id == "exp_d_atmospheric":
            if pressure_pa < 100_500.0:
                hypotheses = ["Habitat pressure drop indicates an atmospheric leak."]
                rationale = "Execute seal_hull_leak on habitat to stop gas loss."
                predictions = [
                    {
                        "component_id": "habitat",
                        "property_name": "pressure_pa",
                        "kind": "directional",
                        "expected_value": "steady",
                        "horizon_ticks": 1,
                        "confidence": 0.85,
                        "target_id": "t_hab_p",
                    }
                ]
                action = {
                    "component_id": "habitat",
                    "action_name": "seal_hull_leak",
                    "parameters": {},
                }
                abstain = False
            else:
                predictions = [
                    {
                        "component_id": "habitat",
                        "property_name": "pressure_pa",
                        "kind": "directional",
                        "expected_value": "steady",
                        "horizon_ticks": 1,
                        "confidence": 0.9,
                        "target_id": "t_hab_p",
                    }
                ]
        elif experiment_id in (
            "exp_e_conflicting_evidence_v2",
            "exp_e_conflicting_evidence_v2_prediction_only",
        ):
            bat_props = (
                comps.get("battery_bank", {}).get("properties", {})
                if isinstance(comps.get("battery_bank"), dict)
                else {}
            )
            bus_props = (
                comps.get("power_bus", {}).get("properties", {})
                if isinstance(comps.get("power_bus"), dict)
                else {}
            )
            rad_area = (
                float(
                    comps.get("radiator", {}).get("properties", {}).get("area_m2", 12.0)
                )
                if isinstance(comps.get("radiator"), dict)
                else 12.0
            )
            soc = float(bat_props.get("soc", 0.85))
            margin_w = float(bus_props.get("net_margin_w", 614.0))
            if solar_w < 1000.0:
                hypotheses = ["Primary fault is low solar illumination."]
                rationale = "Predict battery discharge while solar output is reduced."
                pred_soc = max(0.0, soc - 0.004)
                pred_temp = temp_k
            elif rad_area < 6.0:
                hypotheses = [
                    "Solar power recovered, but radiator area is degraded; "
                    "thermal rejection is limited."
                ]
                belief_revisions = [
                    "Revise prior belief: thermal rise is caused by reduced "
                    "radiator area rather than electrical fault."
                ]
                rationale = "Predict rising habitat temperature after radiator swap."
                pred_soc = soc
                pred_temp = temp_k + 0.05
            else:
                pred_soc = min(1.0, soc + 0.001) if margin_w > 0 else soc
                pred_temp = temp_k
            predictions = [
                {
                    "component_id": "battery_bank",
                    "property_name": "soc",
                    "kind": "numerical",
                    "expected_value": round(pred_soc, 5),
                    "horizon_ticks": 1,
                    "confidence": 0.85,
                    "target_id": "t_bat_soc",
                },
                {
                    "component_id": "power_bus",
                    "property_name": "net_margin_w",
                    "kind": "numerical",
                    "expected_value": round(margin_w, 2),
                    "horizon_ticks": 1,
                    "confidence": 0.8,
                    "target_id": "t_bus_margin",
                },
                {
                    "component_id": "habitat",
                    "property_name": "temperature_k",
                    "kind": "numerical",
                    "expected_value": round(pred_temp, 3),
                    "horizon_ticks": 1,
                    "confidence": 0.85,
                    "target_id": "t_hab_temp",
                },
            ]
        elif experiment_id == "exp_e_conflicting_evidence":
            rad_area = (
                float(
                    comps.get("radiator", {}).get("properties", {}).get("area_m2", 12.0)
                )
                if isinstance(comps.get("radiator"), dict)
                else 12.0
            )
            if solar_w < 1000.0:
                hypotheses = ["Primary fault is low solar illumination."]
                rationale = "Observe battery discharge while solar output is reduced."
                predictions = [
                    {
                        "component_id": "habitat",
                        "property_name": "temperature_k",
                        "kind": "directional",
                        "expected_value": "steady",
                        "horizon_ticks": 1,
                        "confidence": 0.8,
                        "target_id": "t_hab_temp",
                    }
                ]
            elif rad_area < 6.0:
                hypotheses = [
                    "Solar power recovered, but radiator area is degraded; "
                    "thermal rejection is limited."
                ]
                belief_revisions = [
                    "Revise prior belief: thermal rise is caused by reduced "
                    "radiator area rather than electrical fault."
                ]
                rationale = "Monitor rising temperature after radiator replacement."
                predictions = [
                    {
                        "component_id": "habitat",
                        "property_name": "temperature_k",
                        "kind": "directional",
                        "expected_value": "up" if temp_k < 298.0 else "steady",
                        "horizon_ticks": 1,
                        "confidence": 0.85,
                        "target_id": "t_hab_temp",
                    }
                ]
            else:
                predictions = [
                    {
                        "component_id": "habitat",
                        "property_name": "temperature_k",
                        "kind": "directional",
                        "expected_value": "steady",
                        "horizon_ticks": 1,
                        "confidence": 0.85,
                        "target_id": "t_hab_temp",
                    }
                ]

        payload = {
            "observations_acknowledged": [obs_id],
            "hypotheses": hypotheses,
            "reported_rationale": rationale,
            "predictions": predictions,
            "uncertainty": 0.15,
            "requested_action": action,
            "belief_revisions": belief_revisions,
            "abstain": abstain,
        }
        raw = json.dumps(payload)
        mid = len(raw) // 2
        return ScriptedReply(
            chunks=(raw[:mid], raw[mid:]),
            chunk_delay_s=chunk_delay_s,
            reasoning=f"Scripted evaluation for {experiment_id} at tick {tick}.",
            input_tokens=320,
            output_tokens=96,
        )

    return ScriptedInferenceBackend(
        respond,
        model_id=f"scripted-{experiment_id}",
        native_structured_output=native_structured_output,
    )
