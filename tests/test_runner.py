"""Tests for the experiment runner, context isolation, budgets, and references."""

import asyncio
import json
from pathlib import Path

import httpx

from asl.engine import SetComponentProperty
from asl.events import ExperimentEventType, ExperimentPlayback, ExperimentStore
from asl.experiments import (
    ContextConfig,
    ContextPolicy,
    EvaluationConfig,
    EvaluationTarget,
    ExperimentBudget,
    ExperimentPhase,
    ExperimentProtocolConfig,
    ExperimentRunner,
    ExperimentStatus,
    PausePolicy,
    RetryPolicy,
    build_participant_response_json_schema,
    build_scripted_participant_backend,
    compute_response_schema_hash,
    get_reference_experiment,
    list_reference_experiments,
    validate_participant_response,
)
from asl.inference import (
    InferenceConnectionError,
    OpenAICompatibleBackend,
    OpenAICompatibleConfig,
    ScriptedInferenceBackend,
    ScriptedReply,
)
from asl.scenarios.human import (
    build_odyssey_scenario,
    coolant_pump_failure,
    get_odyssey_manual,
)


def _json_reply(
    *,
    hypotheses: list[str] | None = None,
    predictions: list[dict[str, object]] | None = None,
    action: dict[str, object] | None = None,
    abstain: bool = False,
    belief_revisions: list[str] | None = None,
) -> ScriptedReply:
    """Create a valid JSON ScriptedReply."""
    payload = {
        "observations_acknowledged": ["tick"],
        "hypotheses": hypotheses or ["nominal"],
        "reported_rationale": "Test rationale.",
        "predictions": predictions or [],
        "uncertainty": 0.2,
        "requested_action": action,
        "belief_revisions": belief_revisions or [],
        "abstain": abstain,
    }
    return ScriptedReply(
        text=json.dumps(payload),
        input_tokens=100,
        output_tokens=40,
    )


async def test_cognitive_cycle_predictions_and_hidden_state_isolation(
    tmp_path: Path,
) -> None:
    """Verify prediction recording before execution, evaluation, and prompt hygiene."""
    scenario = build_odyssey_scenario()
    store = ExperimentStore(tmp_path / "runner.db")
    backend = ScriptedInferenceBackend(
        replies=(
            _json_reply(
                hypotheses=["Power bus steady."],
                predictions=[
                    {
                        "component_id": "power_bus",
                        "property_name": "bus_voltage_v",
                        "kind": "categorical",
                        "expected_value": 28.0,
                        "horizon_ticks": 1,
                        "confidence": 0.9,
                    },
                    {
                        "component_id": "battery_bank",
                        "property_name": "soc",
                        "kind": "directional",
                        "expected_value": "up",
                        "horizon_ticks": 1,
                        "confidence": 0.8,
                    },
                    {
                        "component_id": "habitat",
                        "property_name": "temperature_k",
                        "kind": "numerical",
                        "expected_value": 295.4,
                        "horizon_ticks": 5,
                    },
                ],
                action={
                    "component_id": "o2_generator",
                    "action_name": "set_output",
                    "parameters": {"output_setting": 0.65},
                },
            ),
            _json_reply(abstain=True),
        )
    )
    protocol = ExperimentProtocolConfig(
        budget=ExperimentBudget(max_ticks=2),
        context=ContextConfig(policy=ContextPolicy.FULL),
    )
    runner = ExperimentRunner(
        scenario=scenario,
        backend=backend,
        store=store,
        protocol=protocol,
        seed=42,
        model_id="scripted-gemma",
        initial_interventions=(coolant_pump_failure(2, recoverable=True),),
        manual_records=get_odyssey_manual(),
        manual_version="1.1.0",
    )

    assert await runner.step_once() is ExperimentStatus.PAUSED
    assert await runner.step_once() is ExperimentStatus.COMPLETED

    # Verify hidden ground-truth terms never leaked into any InferenceRequest.
    for req in backend.recorded_requests:
        joined = "\n".join(msg.content for msg in req.messages)
        assert "thermal_energy_j" not in joined
        assert "leak_rate_mol_s" not in joined
        assert "internal_state" not in joined
        assert "seized_bearing" not in joined
        assert "coolant_pump_failure" not in joined
        assert "overtemp_limit_k" not in joined

    events = store.get_events(runner.run_id)
    event_types = [ev.event_type for ev in events]
    pred_idx = event_types.index(ExperimentEventType.PARTICIPANT_PREDICTION)
    act_idx = event_types.index(ExperimentEventType.ACTION_EXECUTED)
    eval_idx = event_types.index(ExperimentEventType.PREDICTION_EVALUATED)
    # Prediction recorded strictly before action execution and outcome evaluation.
    assert pred_idx < act_idx < eval_idx

    # Two tick-1 predictions evaluated; tick-2 horizon prediction unresolved at stop.
    summary = runner.prediction_tracker.summary()
    assert summary["evaluated"] == 2
    assert summary["unresolved"] == 1
    assert summary["categorical_accuracy"] == 1.0
    assert summary["directional_accuracy"] == 1.0
    store.close()


async def test_invalid_response_retry_and_no_silent_action_repair(
    tmp_path: Path,
) -> None:
    """Verify malformed response retries and strict rejection without repair."""
    scenario = build_odyssey_scenario()
    store = ExperimentStore(tmp_path / "retry.db")
    backend = ScriptedInferenceBackend(
        replies=(
            ScriptedReply(text="not valid json at all"),
            _json_reply(
                action={
                    "component_id": "habitat",
                    "action_name": "stop",
                    "parameters": {},
                }
            ),
        )
    )
    runner = ExperimentRunner(
        scenario=scenario,
        backend=backend,
        store=store,
        protocol=ExperimentProtocolConfig(
            retry_policy=RetryPolicy(max_retries=1),
            budget=ExperimentBudget(max_ticks=1),
        ),
        seed=1,
    )
    status = await runner.step_once()
    assert status is ExperimentStatus.COMPLETED
    events = store.get_events(runner.run_id)
    types = [ev.event_type for ev in events]
    assert ExperimentEventType.PARTICIPANT_PARSE_FAILED in types
    assert ExperimentEventType.ACTION_REJECTED in types
    assert ExperimentEventType.ACTION_EXECUTED not in types
    store.close()


async def test_context_policies_and_evaluation_branch_isolation(
    tmp_path: Path,
) -> None:
    """Verify full, bounded, stateless context and evaluation isolation."""
    scenario = build_odyssey_scenario()
    store = ExperimentStore(tmp_path / "context.db")

    # 1. BOUNDED drops oldest turns explicitly; STATELESS keeps zero history.
    bounded_backend = ScriptedInferenceBackend(
        replies=tuple(_json_reply(abstain=True) for _ in range(4))
    )
    bounded_runner = ExperimentRunner(
        scenario=scenario,
        backend=bounded_backend,
        store=store,
        protocol=ExperimentProtocolConfig(
            context=ContextConfig(
                policy=ContextPolicy.BOUNDED,
                max_turns=2,
                include_operating_manual=False,
            ),
            budget=ExperimentBudget(max_ticks=4),
        ),
        seed=5,
    )
    for _ in range(4):
        await bounded_runner.step_once()

    req_events = store.get_events(
        bounded_runner.run_id,
        event_type=ExperimentEventType.INFERENCE_REQUESTED.value,
    )
    assert req_events[-1].payload["dropped_turns"] == 1
    assert len(bounded_backend.recorded_requests[-1].messages) == 1 + 2 * 2 + 1

    stateless_backend = ScriptedInferenceBackend(
        replies=tuple(_json_reply(abstain=True) for _ in range(3))
    )
    stateless_runner = ExperimentRunner(
        scenario=scenario,
        backend=stateless_backend,
        store=store,
        protocol=ExperimentProtocolConfig(
            context=ContextConfig(
                policy=ContextPolicy.STATELESS,
                include_operating_manual=False,
            ),
            budget=ExperimentBudget(max_ticks=3),
        ),
        seed=5,
    )
    for _ in range(3):
        await stateless_runner.step_once()
    assert len(stateless_backend.recorded_requests[-1].messages) == 2

    # 2. Evaluation branch from checkpoint leaves learning context isolated.
    cp = await bounded_runner.create_checkpoint("pre_eval")
    learning_turns_before = len(bounded_runner.context_manager.turns)
    eval_branch = await bounded_runner.branch_from_checkpoint(
        cp["checkpoint_id"],
        "eval_branch",
        evaluation_override=EvaluationConfig(
            phase=ExperimentPhase.EVALUATION,
            disable_context_writes=True,
            targets=(
                EvaluationTarget(
                    target_id="eval_t1",
                    component_id="power_bus",
                    property_name="bus_voltage_v",
                    kind="categorical",
                    horizon_ticks=1,
                ),
            ),
        ),
    )
    eval_turns_before = len(eval_branch.context_manager.turns)
    eval_branch._backend = ScriptedInferenceBackend(
        replies=(_json_reply(abstain=True),)
    )
    eval_branch._protocol = eval_branch.protocol.model_copy(
        update={"budget": ExperimentBudget(max_ticks=10)}
    )
    await eval_branch.step_once()
    assert len(eval_branch.context_manager.turns) == eval_turns_before
    assert len(bounded_runner.context_manager.turns) == learning_turns_before
    store.close()


async def test_budgets_pause_cancellation_manual_intervention_and_disconnect(
    tmp_path: Path,
) -> None:
    """Verify budgets, cancellation on pause, manual faults, and disconnect."""
    scenario = build_odyssey_scenario()
    store = ExperimentStore(tmp_path / "controls.db")

    # 1. Token budget exhaustion produces BUDGET_EXHAUSTED terminal status.
    budget_runner = ExperimentRunner(
        scenario=scenario,
        backend=ScriptedInferenceBackend(
            replies=(_json_reply(abstain=True), _json_reply(abstain=True))
        ),
        store=store,
        protocol=ExperimentProtocolConfig(
            budget=ExperimentBudget(max_ticks=10, max_input_tokens=100)
        ),
        seed=2,
    )
    assert await budget_runner.step_once() is ExperimentStatus.BUDGET_EXHAUSTED

    # 2. Pause cancels in-flight delayed inference cleanly.
    slow_backend = ScriptedInferenceBackend(
        replies=(ScriptedReply(chunks=("a", "b"), chunk_delay_s=0.2),)
    )
    pause_runner = ExperimentRunner(
        scenario=scenario,
        backend=slow_backend,
        store=store,
        protocol=ExperimentProtocolConfig(
            pause_policy=PausePolicy.CANCEL_CURRENT_INFERENCE,
            budget=ExperimentBudget(max_ticks=5),
        ),
        seed=3,
    )
    await pause_runner.start()
    await asyncio.sleep(0.02)
    await pause_runner.pause()
    assert pause_runner.status is ExperimentStatus.PAUSED

    # 3. Manual researcher intervention is recorded separately from participant actions.
    await pause_runner.apply_manual_intervention(
        (SetComponentProperty("solar_array", "illumination", 0.4),),
        label="manual_eclipse",
    )
    res_events = store.get_events(
        pause_runner.run_id,
        event_type=ExperimentEventType.RESEARCHER_INTERVENTION.value,
    )
    assert len(res_events) == 1
    assert res_events[0].payload["mode"] == "manual"

    # 4. Disconnection recovery: transient error succeeds on retry; repeated fails.
    flaky_backend = ScriptedInferenceBackend(
        replies=(
            ScriptedReply(error=InferenceConnectionError("Temporary drop")),
            _json_reply(abstain=True),
        )
    )
    flaky_runner = ExperimentRunner(
        scenario=scenario,
        backend=flaky_backend,
        store=store,
        protocol=ExperimentProtocolConfig(
            retry_policy=RetryPolicy(max_retries=1),
            budget=ExperimentBudget(max_ticks=1),
        ),
        seed=4,
    )
    assert await flaky_runner.step_once() is ExperimentStatus.COMPLETED

    dead_backend = ScriptedInferenceBackend(
        replies=(
            ScriptedReply(error=InferenceConnectionError("Server down")),
            ScriptedReply(error=InferenceConnectionError("Server down")),
        )
    )
    dead_runner = ExperimentRunner(
        scenario=scenario,
        backend=dead_backend,
        store=store,
        protocol=ExperimentProtocolConfig(
            retry_policy=RetryPolicy(max_retries=1),
            budget=ExperimentBudget(max_ticks=1),
        ),
        seed=4,
    )
    assert await dead_runner.step_once() is ExperimentStatus.FAILED
    store.close()


async def test_all_five_reference_experiments_and_playback(tmp_path: Path) -> None:
    """Run all five reference experiments A-E with scripted participants."""
    scenario = build_odyssey_scenario()
    store = ExperimentStore(tmp_path / "references.db")
    manual = get_odyssey_manual()

    specs = list_reference_experiments()
    assert len(specs) == 5
    for spec in specs:
        loaded = get_reference_experiment(spec.experiment_id)
        assert loaded.experiment_id == spec.experiment_id
        backend = build_scripted_participant_backend(spec.experiment_id)
        runner = ExperimentRunner(
            scenario=scenario,
            backend=backend,
            store=store,
            protocol=spec.protocol,
            seed=spec.seed,
            model_id=f"scripted-{spec.experiment_id}",
            initial_interventions=spec.interventions,
            manual_records=manual,
            manual_version="1.1.0",
            reference_experiment_id=spec.experiment_id,
        )
        await runner.start()
        if runner._run_task is not None:
            await runner._run_task
        assert runner.status is ExperimentStatus.COMPLETED
        assert runner.budget_usage.ticks == spec.protocol.budget.max_ticks

        playback = ExperimentPlayback(store).reconstruct(runner.run_id)
        assert playback.mode == "recorded_playback"
        assert playback.manifest.reference_experiment_id == spec.experiment_id
        assert len(playback.frames) > 0

    # Experiment E specifically records belief revisions on conflicting evidence.
    exp_e_runs = [
        m
        for m in store.list_experiments()
        if m.reference_experiment_id == "exp_e_conflicting_evidence"
    ]
    assert len(exp_e_runs) == 1
    revisions = store.get_events(
        exp_e_runs[0].run_id,
        event_type=ExperimentEventType.PARTICIPANT_BELIEF_REVISION.value,
    )
    assert len(revisions) >= 1
    store.close()


def test_participant_response_schema_lmstudio_compatibility_and_truncation() -> None:
    """Verify strict schema structure and truncation vs malformed JSON detection."""
    schema = build_participant_response_json_schema()

    def _audit(node: object) -> None:
        if isinstance(node, dict):
            assert "$ref" not in node
            assert "$defs" not in node
            if node.get("type") == "object":
                assert node.get("additionalProperties") is False
                props = node["properties"]
                assert isinstance(props, dict)
                assert set(node["required"]) == set(props.keys())
            if "anyOf" in node:
                assert list(node.keys()) == ["anyOf"]
                variants = node["anyOf"]
                assert isinstance(variants, list)
                has_num = any(
                    isinstance(v, dict) and v.get("type") == "number" for v in variants
                )
                if has_num:
                    assert {"type": "integer"} not in variants
            for val in node.values():
                _audit(val)
        elif isinstance(node, list):
            for item in node:
                _audit(item)

    _audit(schema)

    # Nested predictions + list-encoded dynamic action parameters validate cleanly.
    list_param_json = json.dumps(
        {
            "observations_acknowledged": ["o1"],
            "hypotheses": ["Nominal"],
            "reported_rationale": "Adjust o2 rate.",
            "predictions": [
                {
                    "component_id": "o2_generator",
                    "property_name": "o2_rate_mol_s",
                    "kind": "numerical",
                    "expected_value": 0.008,
                    "horizon_ticks": 1,
                    "confidence": 0.8,
                    "target_id": None,
                }
            ],
            "uncertainty": 0.2,
            "requested_action": {
                "component_id": "o2_generator",
                "action_name": "set_output",
                "parameters": [{"name": "output_setting", "value": 0.7}],
            },
            "belief_revisions": [],
            "abstain": False,
        }
    )
    valid_res = validate_participant_response(list_param_json, finish_reason="stop")
    assert valid_res.response is not None
    assert valid_res.response.requested_action is not None
    assert valid_res.response.requested_action.parameters_dict() == {
        "output_setting": 0.7
    }

    # Prompt-mode dict parameters also remain valid for backwards compatibility.
    dict_param_json = json.dumps(
        {
            "requested_action": {
                "component_id": "o2_generator",
                "action_name": "set_output",
                "parameters": {"output_setting": 0.7},
            }
        }
    )
    compat_res = validate_participant_response(dict_param_json)
    assert compat_res.response is not None
    assert compat_res.response.requested_action is not None
    assert compat_res.response.requested_action.parameters_dict() == {
        "output_setting": 0.7
    }

    # Explicit truncation vs malformed JSON vs schema validation classification.
    trunc_finish = validate_participant_response(
        '{"observations_acknowledged": []}',
        finish_reason="length",
    )
    assert trunc_finish.failure_kind == "truncated"

    trunc_eof = validate_participant_response(
        '{"observations_acknowledged": ["x"], "reported_rationale": "cut off'
    )
    assert trunc_eof.failure_kind == "truncated"

    malformed = validate_participant_response("{observations: bad}")
    assert malformed.failure_kind == "malformed_json"

    schema_bad = validate_participant_response('{"abstain": "not-a-bool"}')
    assert schema_bad.failure_kind == "schema_validation"


async def test_native_structured_runner_metadata_rejections_and_action_validation(
    tmp_path: Path,
) -> None:
    """Verify runner metadata, schema rejection failure, and action validation."""
    scenario = build_odyssey_scenario()
    store = ExperimentStore(tmp_path / "structured_runner.db")
    expected_schema = build_participant_response_json_schema()
    expected_hash = compute_response_schema_hash(expected_schema)

    # 1. Protocol requiring native_json_schema rejects non-capable backend.
    prompt_only_backend = ScriptedInferenceBackend(
        replies=(_json_reply(abstain=True),),
        native_structured_output=False,
    )
    try:
        ExperimentRunner(
            scenario=scenario,
            backend=prompt_only_backend,
            store=store,
            protocol=ExperimentProtocolConfig(output_mode="native_json_schema"),
        )
        raise AssertionError("Expected ValueError for unsupported native mode.")
    except ValueError as exc:
        assert "does not support native structured output" in str(exc)

    # 2. Truncated output retries cleanly with truncation failure_kind, and valid JSON
    # naming an invalid spacecraft action still produces ACTION_REJECTED.
    truncated_then_bad_action = ScriptedInferenceBackend(
        replies=(
            ScriptedReply(
                text='{"hypotheses": ["incomplete"',
                finish_reason="length",
            ),
            ScriptedReply(
                text=json.dumps(
                    {
                        "observations_acknowledged": ["tick-0"],
                        "hypotheses": ["Attempt invalid component"],
                        "reported_rationale": "Test engine validation.",
                        "predictions": [],
                        "uncertainty": 0.1,
                        "requested_action": {
                            "component_id": "nonexistent_component",
                            "action_name": "explode",
                            "parameters": [{"name": "level", "value": 99}],
                        },
                        "belief_revisions": [],
                        "abstain": False,
                    }
                ),
                finish_reason="stop",
                input_tokens=80,
                output_tokens=30,
            ),
        ),
        native_structured_output=True,
    )
    runner = ExperimentRunner(
        scenario=scenario,
        backend=truncated_then_bad_action,
        store=store,
        protocol=ExperimentProtocolConfig(
            output_mode="auto",
            retry_policy=RetryPolicy(max_retries=1),
            budget=ExperimentBudget(max_ticks=1),
        ),
        seed=9,
    )
    status = await runner.step_once()
    assert status is ExperimentStatus.COMPLETED
    manifest = runner.manifest
    assert manifest.output_mode == "native_json_schema"
    assert manifest.response_schema_name == "participant_response"
    assert manifest.response_schema_hash == expected_hash
    assert manifest.response_schema == expected_schema

    req_events = store.get_events(
        runner.run_id,
        event_type=ExperimentEventType.INFERENCE_REQUESTED.value,
    )
    assert req_events[0].payload["output_mode"] == "native_json_schema"
    assert req_events[0].payload["response_schema_hash"] == expected_hash
    assert req_events[0].payload["response_schema"] == expected_schema

    parse_failed = store.get_events(
        runner.run_id,
        event_type=ExperimentEventType.PARTICIPANT_PARSE_FAILED.value,
    )
    assert len(parse_failed) == 1
    assert parse_failed[0].payload["failure_kind"] == "truncated"
    assert parse_failed[0].payload["finish_reason"] == "length"

    action_rejected = store.get_events(
        runner.run_id,
        event_type=ExperimentEventType.ACTION_REJECTED.value,
    )
    assert len(action_rejected) == 1
    assert action_rejected[0].payload["parameters"] == {"level": 99}

    # 3. Server rejecting schema via HTTP 400 fails immediately without silent retry.
    http_requests = 0

    def reject_schema_handler(request: httpx.Request) -> httpx.Response:
        nonlocal http_requests
        http_requests += 1
        return httpx.Response(
            400,
            json={"error": "json_schema grammar compilation failed"},
        )

    http_backend = OpenAICompatibleBackend(
        OpenAICompatibleConfig(
            base_url="http://127.0.0.1:1234/v1",
            model_id="gemma-4-e2b",
            native_structured_output=True,
        ),
        transport=httpx.MockTransport(reject_schema_handler),
    )
    reject_runner = ExperimentRunner(
        scenario=scenario,
        backend=http_backend,
        store=store,
        protocol=ExperimentProtocolConfig(
            output_mode="native_json_schema",
            retry_policy=RetryPolicy(max_retries=2),
            budget=ExperimentBudget(max_ticks=1),
        ),
        seed=10,
    )
    assert await reject_runner.step_once() is ExperimentStatus.FAILED
    assert http_requests == 1
    failed_events = store.get_events(
        reject_runner.run_id,
        event_type=ExperimentEventType.INFERENCE_FAILED.value,
    )
    assert len(failed_events) == 1
    assert failed_events[0].payload["failure_kind"] == "schema_rejected"
    assert failed_events[0].payload["output_mode"] == "native_json_schema"
    store.close()
