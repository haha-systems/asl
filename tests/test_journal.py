"""Tests for participant journal schema, prompts, context isolation, and replay."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from asl.events import (
    ExperimentEventType,
    ExperimentManifest,
    ExperimentPlayback,
    ExperimentStore,
    PlaybackFrame,
)
from asl.experiments import (
    JOURNAL_RESPONSE_SCHEMA_VERSION,
    PARTICIPANT_RESPONSE_SCHEMA_VERSION,
    BudgetUsage,
    ContextConfig,
    ContextPolicy,
    EvaluationConfig,
    ExperimentBudget,
    ExperimentPhase,
    ExperimentProtocolConfig,
    ExperimentRunner,
    ParticipantResponse,
    ParticipantResponseV2,
    build_participant_response_format,
    build_participant_response_json_schema,
    estimate_journal_tokens,
    load_prompt_bundle,
    validate_participant_response,
)
from asl.inference import ScriptedInferenceBackend, ScriptedReply
from asl.scenarios.human import (
    SCENARIO_VERSION,
    build_odyssey_scenario,
    get_odyssey_manual,
)
from asl.server import create_app


def _journal_reply(
    journal_entry: str | None,
    *,
    tick_note: str = "obs",
    include_field: bool = True,
    input_tokens: int = 300,
    output_tokens: int = 80,
) -> ScriptedReply:
    """Build a ScriptedReply containing optional verbatim journal_entry."""
    payload: dict[str, object] = {
        "observations_acknowledged": [tick_note],
        "hypotheses": ["Spacecraft systems nominal."],
        "reported_rationale": "Telemetry remains stable.",
        "predictions": [],
        "uncertainty": 0.1,
        "requested_action": None,
        "belief_revisions": [],
        "abstain": False,
    }
    if include_field:
        payload["journal_entry"] = journal_entry
    return ScriptedReply(
        text=json.dumps(payload),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def test_versioned_schema_v1_vs_v2_validation_and_prompts() -> None:
    """Verify schema v1 rejects journal_entry while v2 permits null/empty/free-form."""
    payload_with_journal = json.dumps(
        {
            "observations_acknowledged": ["obs-0"],
            "hypotheses": ["Nominal"],
            "reported_rationale": "Checking bus.",
            "journal_entry": "Quiet orbit today.",
        }
    )

    # Schema 1.0.0 rejects extra journal_entry and excludes it from JSON Schema
    schema_v1 = build_participant_response_json_schema(
        PARTICIPANT_RESPONSE_SCHEMA_VERSION
    )
    assert "journal_entry" not in schema_v1["properties"]  # type: ignore[operator]
    res_v1 = validate_participant_response(
        payload_with_journal,
        schema_version=PARTICIPANT_RESPONSE_SCHEMA_VERSION,
    )
    assert res_v1.response is None
    assert res_v1.failure_kind == "schema_validation"

    # Schema 2.0.0 includes nullable journal_entry (null, "", omitted, or 1+ chars)
    fmt_v2 = build_participant_response_format(
        strict=True,
        schema_version=JOURNAL_RESPONSE_SCHEMA_VERSION,
    )
    assert fmt_v2.name == "participant_response_v2"
    props_v2 = fmt_v2.schema["properties"]
    assert isinstance(props_v2, dict)
    assert "journal_entry" in props_v2

    res_v2_text = validate_participant_response(
        payload_with_journal,
        schema_version=JOURNAL_RESPONSE_SCHEMA_VERSION,
    )
    assert isinstance(res_v2_text.response, ParticipantResponseV2)
    assert res_v2_text.response.journal_entry == "Quiet orbit today."

    for candidate in (
        {"journal_entry": None},
        {"journal_entry": ""},
        {"journal_entry": "."},
        {},
    ):
        raw = json.dumps({"observations_acknowledged": ["ok"], **candidate})
        parsed = validate_participant_response(
            raw,
            schema_version=JOURNAL_RESPONSE_SCHEMA_VERSION,
        )
        assert parsed.response is not None

    bad_type = validate_participant_response(
        json.dumps({"journal_entry": 123}),
        schema_version=JOURNAL_RESPONSE_SCHEMA_VERSION,
    )
    assert bad_type.response is None
    assert bad_type.failure_kind == "schema_validation"

    # Original prompts stay v1.0.0; narrative journal prompts enable v2.0.0
    for pid in ("p0", "p1", "p2", "p3", "p4"):
        bundle = load_prompt_bundle(pid)
        assert bundle.supported_response_schema_version == "1.0.0"
        assert bundle.journal_enabled is False

    for pid in ("p2_journal", "p3_journal", "p4_journal"):
        bundle = load_prompt_bundle(pid)
        assert bundle.version == "2.0.0"
        assert bundle.supported_response_schema_version == "2.0.0"
        assert bundle.journal_enabled is True
        assert "journal_entry" in bundle.system_template
        assert "not transmitted" in bundle.system_template


async def test_journal_persistence_token_estimates_and_context_policies(
    tmp_path: Path,
) -> None:
    """Verify verbatim entries, token estimate labels, and context isolation."""
    store = ExperimentStore(tmp_path / "journal_ctx.db")
    try:
        verbatim_0 = "First reflection.\n  Preserves whitespace & line breaks!"
        verbatim_2 = "Second reflection after empty ticks."
        backend_stateless = ScriptedInferenceBackend(
            [
                _journal_reply(verbatim_0, tick_note="t0"),
                _journal_reply(None, tick_note="t1"),
                _journal_reply("", tick_note="t2"),
                _journal_reply(verbatim_2, tick_note="t3"),
            ],
            native_structured_output=True,
        )
        runner_stateless = ExperimentRunner(
            scenario=build_odyssey_scenario(),
            backend=backend_stateless,
            store=store,
            protocol=ExperimentProtocolConfig(
                prompt_id="p2_journal",
                context=ContextConfig(policy=ContextPolicy.STATELESS),
                budget=ExperimentBudget(max_ticks=5, max_inference_requests=10),
            ),
            manual_records=get_odyssey_manual(),
            manual_version=SCENARIO_VERSION,
        )
        for _ in range(4):
            await runner_stateless.step_once()

        # Exactly 1 inference request per tick (no extra journal requests)
        assert len(backend_stateless.recorded_requests) == 4
        assert runner_stateless.manifest.journal_enabled is True
        assert (
            runner_stateless.manifest.response_schema_version
            == JOURNAL_RESPONSE_SCHEMA_VERSION
        )

        # STATELESS excludes prior journal entries from subsequent tick prompts
        for req in backend_stateless.recorded_requests[1:]:
            joined = "\n".join(m.content for m in req.messages)
            assert verbatim_0 not in joined

        # Null and empty entries do not produce empty journal events
        j_events = store.get_events(
            runner_stateless.run_id,
            event_type=ExperimentEventType.PARTICIPANT_JOURNAL_ENTRY.value,
        )
        assert len(j_events) == 2
        assert j_events[0].tick == 0
        assert j_events[0].payload["entry_text"] == verbatim_0
        assert j_events[0].payload["char_count"] == len(verbatim_0)
        assert j_events[0].payload["measured_journal_tokens"] is None
        assert j_events[0].payload[
            "estimated_journal_tokens"
        ] == estimate_journal_tokens(verbatim_0)
        assert j_events[0].payload["token_measurement_source"] == "client_estimated"
        assert j_events[0].payload["observation_id"]
        assert j_events[0].payload["request_id"].startswith("inf-0-")
        assert j_events[1].tick == 3
        assert j_events[1].payload["entry_text"] == verbatim_2

        # Budget usage tracks estimated journal tokens separately from output_tokens
        expected_est = estimate_journal_tokens(verbatim_0) + estimate_journal_tokens(
            verbatim_2
        )
        assert runner_stateless.budget_usage.journal_entries == 2
        assert runner_stateless.budget_usage.journal_chars == len(verbatim_0) + len(
            verbatim_2
        )
        assert runner_stateless.budget_usage.estimated_journal_tokens == expected_est
        assert runner_stateless.budget_usage.output_tokens == 320

        # BOUNDED (max_turns=1) keeps tick N-1 journal text and drops tick N-2
        backend_bounded = ScriptedInferenceBackend(
            [
                _journal_reply("ENTRY_ZERO_MARKER"),
                _journal_reply("ENTRY_ONE_MARKER"),
                _journal_reply("ENTRY_TWO_MARKER"),
            ],
            native_structured_output=True,
        )
        runner_bounded = ExperimentRunner(
            scenario=build_odyssey_scenario(),
            backend=backend_bounded,
            store=store,
            protocol=ExperimentProtocolConfig(
                prompt_id="p3_journal",
                context=ContextConfig(policy=ContextPolicy.BOUNDED, max_turns=1),
                budget=ExperimentBudget(max_ticks=5),
            ),
            manual_records=get_odyssey_manual(),
            manual_version=SCENARIO_VERSION,
        )
        await runner_bounded.step_once()
        await runner_bounded.step_once()
        await runner_bounded.step_once()
        req2_text = "\n".join(
            m.content for m in backend_bounded.recorded_requests[2].messages
        )
        assert "ENTRY_ONE_MARKER" in req2_text
        assert "ENTRY_ZERO_MARKER" not in req2_text

        # EVALUATION (disable_context_writes=True) never leaks journal entries
        backend_eval = ScriptedInferenceBackend(
            [
                _journal_reply("EVAL_ISOLATED_MARKER"),
                _journal_reply("EVAL_NEXT_MARKER"),
            ],
            native_structured_output=True,
        )
        runner_eval = ExperimentRunner(
            scenario=build_odyssey_scenario(),
            backend=backend_eval,
            store=store,
            protocol=ExperimentProtocolConfig(
                prompt_id="p4_journal",
                context=ContextConfig(policy=ContextPolicy.FULL),
                evaluation=EvaluationConfig(
                    phase=ExperimentPhase.EVALUATION,
                    disable_context_writes=True,
                ),
            ),
        )
        await runner_eval.step_once()
        await runner_eval.step_once()
        eval_req1_text = "\n".join(
            m.content for m in backend_eval.recorded_requests[1].messages
        )
        assert "EVAL_ISOLATED_MARKER" not in eval_req1_text
    finally:
        store.close()


async def test_journal_checkpoints_branches_playback_export_and_legacy_compat(
    tmp_path: Path,
) -> None:
    """Verify journal entries across checkpoints, branches, exports, and playback."""
    store = ExperimentStore(tmp_path / "journal_replay.db")
    try:
        runner = ExperimentRunner(
            scenario=build_odyssey_scenario(),
            backend=ScriptedInferenceBackend(
                [
                    _journal_reply("PARENT_TICK0_ENTRY"),
                    _journal_reply("PARENT_TICK1_ENTRY"),
                    _journal_reply("BRANCH_TICK1_ENTRY"),
                ],
                native_structured_output=True,
            ),
            store=store,
            protocol=ExperimentProtocolConfig(
                prompt_id="p2_journal",
                context=ContextConfig(policy=ContextPolicy.FULL),
            ),
        )
        await runner.step_once()
        cp = await runner.create_checkpoint("after_t0")

        # Branch after tick 0 before parent writes tick 1
        branch = await runner.branch_from_checkpoint(
            cp["checkpoint_id"],
            "journal-branch",
        )
        await runner.step_once()
        await branch.step_once()

        parent_summary = runner.snapshot_summary()
        assert [e["entry_text"] for e in parent_summary["journal_entries"]] == [
            "PARENT_TICK0_ENTRY",
            "PARENT_TICK1_ENTRY",
        ]

        # Reconstruct parent via offline playback
        parent_playback = ExperimentPlayback(store).reconstruct(runner.run_id)
        assert [
            e["entry_text"] for e in parent_playback.frames[-1].journal_entries
        ] == ["PARENT_TICK0_ENTRY", "PARENT_TICK1_ENTRY"]

        # Branch preserves inherited tick 0 entry and stays isolated from parent tick 1
        branch_playback = ExperimentPlayback(store).reconstruct(branch.run_id)
        assert [
            e["entry_text"] for e in branch_playback.frames[-1].journal_entries
        ] == ["PARENT_TICK0_ENTRY", "BRANCH_TICK1_ENTRY"]
        assert "PARENT_TICK1_ENTRY" not in json.dumps(branch.snapshot_summary())

        # Export writes verbatim entries into JSONL and manifest
        manifest_path, events_path = store.export_experiment(
            runner.run_id,
            tmp_path / "exports",
        )
        exported_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert exported_manifest["journal_enabled"] is True
        assert exported_manifest["response_schema_version"] == "2.0.0"
        jsonl_events = [
            json.loads(line)
            for line in events_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        exported_journal = [
            ev["payload"]
            for ev in jsonl_events
            if ev["event_type"] == ExperimentEventType.PARTICIPANT_JOURNAL_ENTRY.value
        ]
        assert [item["entry_text"] for item in exported_journal] == [
            "PARENT_TICK0_ENTRY",
            "PARENT_TICK1_ENTRY",
        ]
    finally:
        store.close()

    # Historical compatibility: legacy v1 manifests, budgets, and frames deserialize
    legacy_manifest = ExperimentManifest.model_validate(
        {
            "run_id": "legacy-v1-run",
            "protocol_id": "odyssey_cognitive_v1",
            "protocol_version": "1.0.0",
            "scenario_id": "odyssey_human_spacecraft",
            "scenario_version": "1.1.0",
            "scenario_compatibility_id": "c-legacy",
            "simulation_seed": 42,
            "backend_name": "scripted",
            "backend_version": "1.0.0",
        }
    )
    assert legacy_manifest.journal_enabled is False
    assert legacy_manifest.response_schema_version == "1.0.0"
    legacy_budget = BudgetUsage.model_validate({"ticks": 2})
    assert legacy_budget.journal_entries == 0
    assert legacy_budget.estimated_journal_tokens == 0
    legacy_frame = PlaybackFrame.model_validate(
        {
            "sequence_number": 0,
            "tick": 0,
            "timestamp_utc": "2026-12-14T00:00:00Z",
            "event_type": "experiment_created",
        }
    )
    assert legacy_frame.journal_entries == []

    # Server /api/experiments/{run_id}/export includes journal_entries + manifest
    app = create_app(db_path=tmp_path / "srv.db", export_dir=tmp_path / "srv_exp")
    with TestClient(app) as client:
        prompts_res = client.get("/api/prompts")
        assert prompts_res.status_code == 200
        by_id = {p["prompt_id"]: p for p in prompts_res.json()["prompts"]}
        assert by_id["p2"]["journal_enabled"] is False
        assert by_id["p2_journal"]["journal_enabled"] is True

        created = client.post(
            "/api/experiments",
            json={
                "scenario_id": "odyssey_human_spacecraft",
                "protocol": {"prompt_id": "p2_journal"},
                "backend": {"backend_type": "scripted"},
            },
        )
        assert created.status_code == 200
        assert created.json()["manifest"]["journal_enabled"] is True
        run_id = created.json()["manifest"]["run_id"]
        export_res = client.get(f"/api/experiments/{run_id}/export")
        assert export_res.status_code == 200
        assert "journal_entries" in export_res.json()
        assert ParticipantResponse.model_fields  # preserve v1 model symbol
