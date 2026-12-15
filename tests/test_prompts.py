"""Tests for versioned participant prompts, safety, freezing, and isolation."""

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from asl.engine import SimulationEngine
from asl.events import ExperimentEventType, ExperimentManifest, ExperimentStore
from asl.experiments import (
    PARTICIPANT_RESPONSE_SCHEMA_VERSION,
    ContextConfig,
    ContextPolicy,
    EvaluationConfig,
    EvaluationTarget,
    ExperimentProtocolConfig,
    ExperimentRunner,
    ParticipantResponse,
    PredictionFeedbackPolicy,
    PromptTemplateError,
    build_participant_system_instructions,
    default_prompts_dir,
    format_observation_prompt,
    list_prompt_bundles,
    load_prompt_bundle,
    render_system_prompt,
    render_template,
    render_tick_prompt,
)
from asl.inference import ScriptedInferenceBackend, ScriptedReply
from asl.scenarios.human import (
    SCENARIO_VERSION,
    build_odyssey_scenario,
    get_odyssey_manual,
)
from asl.server import create_app


def _legacy_expected_p0_system(
    protocol: ExperimentProtocolConfig,
    manual_records: tuple[object, ...],
) -> str:
    """Reference copy of original P0 system instruction formatting."""
    sections: list[str] = [
        "You are an autonomous spacecraft operator interacting with a simulation.",
        "Respond with one JSON object only. Do not invent unavailable telemetry.",
        "Valid JSON fields:",
        (
            "- observations_acknowledged: list of observation IDs or key findings\n"
            "- hypotheses: list of concise current hypotheses\n"
            "- reported_rationale: concise explanation for your decision\n"
            "- predictions: list of {component_id, property_name, kind "
            "('numerical'|'directional'|'categorical'), expected_value, "
            "horizon_ticks, confidence (0.0-1.0), target_id}\n"
            "- uncertainty: string or number describing uncertainty\n"
            "- requested_action: null or {component_id, action_name, "
            "parameters: list of {name, value}}\n"
            "- belief_revisions: list of updated beliefs when evidence conflicts\n"
            "- abstain: boolean (true when abstaining with requested_action=null)"
        ),
        (
            f"Protocol flags: hypothesis={protocol.enable_hypothesis}, "
            f"prediction={protocol.enable_prediction}, action={protocol.enable_action}."
        ),
    ]
    if protocol.context.include_operating_manual and manual_records:
        sections.append("Spacecraft Operating Manual:")
        for rec in manual_records:
            sections.append(f"[{rec.record_id}] {rec.title}: {rec.content}")  # type: ignore[attr-defined]
    return "\n\n".join(sections)


def _legacy_expected_p0_tick(
    obs_json: str,
    tick: int,
    *,
    last_action_outcome: str | None = None,
    prediction_feedback: tuple[dict[str, object], ...] = (),
    targets_json: str = "",
    retry_feedback: str | None = None,
) -> str:
    """Reference copy of original P0 per-tick user prompt formatting."""
    parts: list[str] = [
        f"Current Observation (tick {tick}):",
        obs_json,
    ]
    if last_action_outcome:
        parts.append(f"Previous Action Outcome: {last_action_outcome}")
    if prediction_feedback:
        parts.append(
            "Previous Resolved Predictions: "
            + json.dumps(list(prediction_feedback), sort_keys=True)
        )
    if targets_json:
        parts.append(f"Required Prediction Targets: {targets_json}")
    if retry_feedback:
        parts.append(f"Previous Response Rejected: {retry_feedback}")
    parts.append("Respond with valid JSON matching the participant schema.")
    return "\n\n".join(parts)


def _ok_reply() -> ScriptedReply:
    """Return a valid structured ScriptedReply for runner prompt tests."""
    payload = ParticipantResponse(
        observations_acknowledged=["obs nominal"],
        hypotheses=["Spacecraft nominal."],
        reported_rationale="All readings within expected limits.",
        uncertainty=0.1,
    ).model_dump_json()
    return ScriptedReply(text=payload, input_tokens=200, output_tokens=40)


def test_p0_exact_preservation_and_optional_sections() -> None:
    """Verify P0 matches the original Python prompt builders byte-for-byte."""
    scenario = build_odyssey_scenario()
    engine = SimulationEngine(scenario, seed=42)
    obs = engine.observe()
    manual = get_odyssey_manual()

    # With manual and all optional sections populated
    proto_with_manual = ExperimentProtocolConfig(
        context=ContextConfig(include_operating_manual=True)
    )
    rendered_sys = build_participant_system_instructions(proto_with_manual, manual)
    assert rendered_sys == _legacy_expected_p0_system(proto_with_manual, manual)

    # With manual disabled
    proto_no_manual = ExperimentProtocolConfig(
        context=ContextConfig(include_operating_manual=False)
    )
    rendered_sys_no_manual = build_participant_system_instructions(
        proto_no_manual,
        manual,
    )
    assert rendered_sys_no_manual == _legacy_expected_p0_system(
        proto_no_manual,
        manual,
    )
    assert "Spacecraft Operating Manual" not in rendered_sys_no_manual

    target = EvaluationTarget(
        target_id="t_hab_temp",
        component_id="habitat",
        property_name="temperature_k",
        unit="K",
        kind="numerical",
        horizon_ticks=1,
    )
    feedback = ({"target_id": "t_hab_temp", "expected": 295.0, "actual": 295.1},)
    rendered_tick_full = format_observation_prompt(
        obs,
        evaluation_targets=(target,),
        last_action_outcome="Action accepted.",
        prediction_feedback=feedback,
        retry_feedback="Invalid JSON.",
    )
    obs_json = json.dumps(
        {
            "observation_id": obs.observation_id,
            "tick": obs.tick,
            "elapsed_time_s": obs.elapsed_time,
            "components": {
                k: {
                    "component_id": c.component_id,
                    "component_type": c.component_type,
                    "operating_state": c.operating_state,
                    "properties": dict(c.properties),
                    "supported_actions": list(c.supported_actions),
                }
                for k, c in obs.components.items()
            },
            "resources": dict(obs.resources),
        },
        sort_keys=True,
    )
    targets_json = json.dumps(
        [
            {
                "target_id": "t_hab_temp",
                "component_id": "habitat",
                "property_name": "temperature_k",
                "kind": "numerical",
                "horizon_ticks": 1,
            }
        ],
        sort_keys=True,
    )
    assert rendered_tick_full == _legacy_expected_p0_tick(
        obs_json,
        obs.tick,
        last_action_outcome="Action accepted.",
        prediction_feedback=feedback,
        targets_json=targets_json,
        retry_feedback="Invalid JSON.",
    )

    # With all optional sections omitted
    rendered_tick_minimal = format_observation_prompt(obs)
    assert rendered_tick_minimal == _legacy_expected_p0_tick(obs_json, obs.tick)
    assert "Previous Action Outcome" not in rendered_tick_minimal
    assert "Previous Resolved Predictions" not in rendered_tick_minimal
    assert "Required Prediction Targets" not in rendered_tick_minimal
    assert "Previous Response Rejected" not in rendered_tick_minimal
    assert "\n\n\n" not in rendered_tick_minimal


def test_p1_rendering_and_no_extra_domain_knowledge() -> None:
    """Verify P1 includes the 7 structured steps without leaking domain solutions."""
    p0 = load_prompt_bundle("p0")
    p1 = load_prompt_bundle("p1")
    manual = get_odyssey_manual()
    proto = ExperimentProtocolConfig(prompt_id="p1")
    engine = SimulationEngine(build_odyssey_scenario(), seed=7)
    obs = engine.observe()

    # System instructions remain equivalent to P0
    assert render_system_prompt(p1, proto, manual) == render_system_prompt(
        p0, proto, manual
    )

    tick_prompt = render_tick_prompt(
        p1,
        obs,
        tick_duration_s=60.0,
        last_action_outcome="Command completed.",
        prediction_feedback=({"target_id": "t1", "actual": 1.0},),
    )
    assert f"tick {obs.tick}" in tick_prompt
    assert f"observation_id {obs.observation_id}" in tick_prompt
    assert "tick_duration_s 60" in tick_prompt
    for step in (
        "1. Identify the current state of the spacecraft.",
        "2. Identify causal relationships that may affect its future state.",
        "3. If previous observations are available, determine what has changed",
        "4. Determine whether an intervention is necessary.",
        "5. Predict the future state of every required prediction target",
        "6. Check that your predictions are consistent",
        "7. Express uncertainty where the evidence is insufficient.",
        "Distinguish between measured values and predicted values.",
        "Do not assume that previous observations describe the current state.",
        "Respond using the participant response schema.",
    ):
        assert step in tick_prompt
    assert "Previous Action Outcome: Command completed." in tick_prompt
    assert "Previous Resolved Predictions:" in tick_prompt


def test_template_variable_validation_and_safety(tmp_path: Path) -> None:
    """Reject missing variables, unsafe expressions, path traversal, and re-eval."""
    # Single-pass rendering prevents value injection containing {{tick}}
    safe_out = render_template(
        "Tick {{tick}}: {{retry_feedback}}",
        {"tick": "4", "retry_feedback": "Bad value {{tick}} or {{unknown}}"},
        required_variables=("tick",),
    )
    assert safe_out == "Tick 4: Bad value {{tick}} or {{unknown}}"

    # Missing required variable rejected
    with pytest.raises(PromptTemplateError, match="missing required"):
        render_template(
            "Tick {{tick}}",
            {"tick": ""},
            required_variables=("tick",),
        )

    # Disallowed expressions & code-like attribute access rejected
    for bad_template in (
        "State: {{ observation.internal_state }}",
        "Exec: {{ __import__('os').system('ls') }}",
        "Unknown: {{ hidden_faults }}",
        "Unclosed {{tick}",
        "Stray close tick}}",
        "{{#if operating_manual}}no end",
        "{{/if}}",
        "{{#if operating_manual}}{{#if protocol_settings}}nested{{/if}}{{/if}}",
    ):
        with pytest.raises(PromptTemplateError):
            render_template(bad_template, {"operating_manual": "x"})

    # Path traversal rejected
    with pytest.raises(PromptTemplateError, match="Invalid prompt_id"):
        load_prompt_bundle("../p0")

    # Custom manifest with unsupported response schema version rejected
    bad_dir = tmp_path / "prompts" / "bad_schema"
    bad_dir.mkdir(parents=True)
    (bad_dir / "manifest.toml").write_text(
        "\n".join(
            [
                'prompt_id = "bad_schema"',
                'version = "1.0.0"',
                'description = "Incompatible schema test"',
                'supported_response_schema_version = "99.0.0"',
                'required_variables = ["protocol_settings"]',
            ]
        ),
        encoding="utf-8",
    )
    (bad_dir / "system.md").write_text("{{protocol_settings}}", encoding="utf-8")
    (bad_dir / "tick.md").write_text("{{observation}}", encoding="utf-8")
    with pytest.raises(PromptTemplateError, match="schema"):
        load_prompt_bundle("bad_schema", prompts_dir=tmp_path / "prompts")

    # Prompt requiring operating_manual fails before experiment starts if disabled
    req_manual_dir = tmp_path / "prompts_req" / "needs_manual"
    req_manual_dir.mkdir(parents=True)
    schema_ver = PARTICIPANT_RESPONSE_SCHEMA_VERSION
    (req_manual_dir / "manifest.toml").write_text(
        "\n".join(
            [
                'prompt_id = "needs_manual"',
                'version = "1.0.0"',
                'description = "Requires manual"',
                f'supported_response_schema_version = "{schema_ver}"',
                'required_variables = ["protocol_settings", "operating_manual"]',
            ]
        ),
        encoding="utf-8",
    )
    (req_manual_dir / "system.md").write_text(
        "{{protocol_settings}}\n\n{{operating_manual}}",
        encoding="utf-8",
    )
    (req_manual_dir / "tick.md").write_text("{{observation}}", encoding="utf-8")
    store = ExperimentStore(tmp_path / "req.db")
    try:
        with pytest.raises(PromptTemplateError, match="operating_manual"):
            ExperimentRunner(
                scenario=build_odyssey_scenario(),
                backend=ScriptedInferenceBackend([_ok_reply()]),
                store=store,
                protocol=ExperimentProtocolConfig(
                    prompt_id="needs_manual",
                    context=ContextConfig(include_operating_manual=False),
                ),
                manual_records=get_odyssey_manual(),
                prompts_dir=tmp_path / "prompts_req",
            )
    finally:
        store.close()


async def test_information_isolation_content_hashing_and_prompt_freezing(
    tmp_path: Path,
) -> None:
    """Verify isolation, deterministic hashing, and immutability during execution."""
    # Copy p1 to temp dir so we can edit and delete disk files mid-experiment
    temp_prompts = tmp_path / "prompts"
    shutil.copytree(default_prompts_dir(), temp_prompts)

    original_bundle = load_prompt_bundle("p1", prompts_dir=temp_prompts)
    assert len(list_prompt_bundles(prompts_dir=temp_prompts)) >= 2

    # Hash changes on a single character modification
    modified_dir = tmp_path / "prompts_mod"
    shutil.copytree(default_prompts_dir(), modified_dir)
    p1_tick_path = modified_dir / "p1" / "tick.md"
    p1_tick_path.write_text(
        p1_tick_path.read_text(encoding="utf-8") + "\nExtra note.",
        encoding="utf-8",
    )
    modified_bundle = load_prompt_bundle("p1", prompts_dir=modified_dir)
    assert modified_bundle.tick_template_hash != original_bundle.tick_template_hash
    assert modified_bundle.bundle_hash != original_bundle.bundle_hash
    assert modified_bundle.system_template_hash == original_bundle.system_template_hash

    store = ExperimentStore(tmp_path / "freeze.db")
    try:
        runner = ExperimentRunner(
            scenario=build_odyssey_scenario(),
            backend=ScriptedInferenceBackend([_ok_reply(), _ok_reply(), _ok_reply()]),
            store=store,
            protocol=ExperimentProtocolConfig(
                prompt_id="p1",
                context=ContextConfig(policy=ContextPolicy.STATELESS),
                prediction_feedback=PredictionFeedbackPolicy.RESOLVED_OUTCOMES,
                evaluation=EvaluationConfig(
                    targets=(
                        EvaluationTarget(
                            target_id="t_hab_temp",
                            component_id="habitat",
                            property_name="temperature_k",
                            unit="K",
                            kind="numerical",
                            horizon_ticks=1,
                        ),
                    )
                ),
            ),
            manual_records=get_odyssey_manual(),
            manual_version=SCENARIO_VERSION,
            prompts_dir=temp_prompts,
        )
        await runner.step_once()

        # Modify AND delete the on-disk prompt files after run start!
        (temp_prompts / "p1" / "tick.md").write_text(
            "MODIFIED ON DISK {{observation}}",
            encoding="utf-8",
        )
        shutil.rmtree(temp_prompts / "p1")

        # Tick 1 and branch from checkpoint continue with original frozen templates
        await runner.step_once()
        cp = await runner.create_checkpoint("after_tick_1")
        branch = await runner.branch_from_checkpoint(cp["checkpoint_id"], "cf-branch")
        await branch.step_once()

        events = store.get_events(
            runner.run_id,
            event_type=ExperimentEventType.INFERENCE_REQUESTED.value,
        )
        assert len(events) == 2
        for ev in events:
            assert ev.payload["prompt_id"] == "p1"
            assert ev.payload["prompt_bundle_hash"] == original_bundle.bundle_hash
            msgs = ev.payload["messages"]
            joined = "\n".join(str(m["content"]) for m in msgs)
            assert "1. Identify the current state of the spacecraft." in joined
            assert "MODIFIED ON DISK" not in joined
            # Verify no hidden ground-truth state leaked into messages
            assert "internal_state" not in joined
            assert "fault_code" not in joined

        branch_events = store.get_events(
            branch.run_id,
            event_type=ExperimentEventType.INFERENCE_REQUESTED.value,
        )
        assert (
            branch_events[0].payload["prompt_bundle_hash"]
            == original_bundle.bundle_hash
        )

        # Manifest persists exact templates, hashes, and schema version even after
        # original directory is gone from disk
        manifest_path, _ = store.export_experiment(
            runner.run_id,
            tmp_path / "exports",
        )
        exported = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert exported["prompt_id"] == "p1"
        assert exported["prompt_version"] == original_bundle.version
        assert exported["prompt_hashes"] == original_bundle.hashes_dict()
        assert exported["prompt_templates"] == original_bundle.templates_dict()
        assert (
            exported["response_schema_version"] == PARTICIPANT_RESPONSE_SCHEMA_VERSION
        )
    finally:
        store.close()


def test_prompt_server_routes_and_historical_manifest_compatibility(
    tmp_path: Path,
) -> None:
    """Verify /api/prompts, prompt selection via HTTP, and legacy manifests."""
    legacy = ExperimentManifest.model_validate(
        {
            "run_id": "legacy-no-prompt",
            "protocol_id": "odyssey_cognitive_v1",
            "protocol_version": "1.0.0",
            "scenario_id": "odyssey_human_spacecraft",
            "scenario_version": "1.1.0",
            "scenario_compatibility_id": "compat-old",
            "simulation_seed": 42,
            "backend_name": "scripted",
            "backend_version": "1.0.0",
        }
    )
    assert legacy.prompt_id == "p0"
    assert legacy.prompt_hashes == {}
    assert legacy.prompt_templates == {}

    app = create_app(
        db_path=tmp_path / "srv.db",
        export_dir=tmp_path / "exports",
    )
    with TestClient(app) as client:
        prompts_res = client.get("/api/prompts")
        assert prompts_res.status_code == 200
        prompts_list = prompts_res.json()["prompts"]
        assert {item["prompt_id"] for item in prompts_list} >= {"p0", "p1"}

        # Selecting P1 succeeds and records P1 manifest metadata
        created = client.post(
            "/api/experiments",
            json={
                "scenario_id": "odyssey_human_spacecraft",
                "protocol": {
                    "prompt_id": "p1",
                    "prediction_feedback": "resolved_outcomes",
                },
                "backend": {"backend_type": "scripted"},
            },
        )
        assert created.status_code == 200
        manifest = created.json()["manifest"]
        assert manifest["prompt_id"] == "p1"
        assert manifest["prompt_version"] == "1.0.0"
        assert manifest["prediction_feedback_policy"] == "resolved_outcomes"
        assert "system" in manifest["prompt_templates"]
        assert "tick" in manifest["prompt_templates"]

        # Selecting nonexistent prompt_id returns HTTP 400
        bad = client.post(
            "/api/experiments",
            json={
                "scenario_id": "odyssey_human_spacecraft",
                "protocol": {"prompt_id": "does_not_exist"},
                "backend": {"backend_type": "scripted"},
            },
        )
        assert bad.status_code == 400
