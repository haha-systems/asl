"""Tests verifying token-based context capacity and removal of char limits."""

import json
from pathlib import Path

import httpx

from asl.events import ExperimentEventType, ExperimentManifest, ExperimentStore
from asl.experiments import (
    ContextConfig,
    ContextIntegrityMonitor,
    ContextManager,
    ContextPolicy,
    ExperimentBudget,
    ExperimentProtocolConfig,
    ExperimentRunner,
    ExperimentStatus,
    ParticipantResponse,
    RetryPolicy,
)
from asl.inference import (
    OpenAICompatibleBackend,
    OpenAICompatibleConfig,
    SamplingConfig,
    ScriptedInferenceBackend,
    ScriptedReply,
)
from asl.scenarios.human import (
    SCENARIO_VERSION,
    build_odyssey_scenario,
    get_odyssey_manual,
)


def _ok_reply(*, text_padding: str = "", input_tokens: int = 200) -> ScriptedReply:
    """Return a valid structured ScriptedReply with optional large rationale text."""
    rationale = "Nominal readings."
    if text_padding:
        rationale = f"{rationale} {text_padding}"
    payload = ParticipantResponse(
        observations_acknowledged=["obs ok"],
        hypotheses=["Spacecraft nominal."],
        reported_rationale=rationale,
        uncertainty=0.1,
    ).model_dump_json()
    return ScriptedReply(
        text=payload,
        input_tokens=input_tokens,
        output_tokens=40,
    )


def test_character_limits_removed_and_historical_manifests_compatible() -> None:
    """Confirm char-limit fields are removed while legacy payloads still load."""
    assert "max_chars" not in ContextConfig.model_fields
    assert "max_context_chars" not in ExperimentBudget.model_fields

    # Historical protocol, budget, context config, and manifest with char limits load
    legacy_proto = ExperimentProtocolConfig.model_validate(
        {
            "context": {
                "policy": "bounded",
                "max_turns": 6,
                "max_chars": 64_000,
                "include_operating_manual": True,
            },
            "budget": {
                "max_ticks": 10,
                "max_context_chars": 64_000,
            },
        }
    )
    assert legacy_proto.context.max_turns == 6
    assert legacy_proto.budget.max_ticks == 10

    legacy_manifest = ExperimentManifest.model_validate(
        {
            "run_id": "legacy-char-run",
            "protocol_id": "odyssey_cognitive_v1",
            "protocol_version": "2.0.0",
            "scenario_id": "odyssey_human_spacecraft",
            "scenario_version": "1.1.0",
            "scenario_compatibility_id": "compat-old",
            "simulation_seed": 42,
            "backend_name": "scripted",
            "backend_version": "1.0.0",
            "context_policy": {"policy": "bounded", "max_chars": 64_000},
            "budgets": {"max_ticks": 10, "max_context_chars": 64_000},
        }
    )
    assert legacy_manifest.context_policy["max_chars"] == 64_000


async def test_large_context_no_premature_exhaustion_or_char_truncation(
    tmp_path: Path,
) -> None:
    """Contexts far above 64k chars do not fail or truncate silently by chars."""
    big_chunk = "X" * 45_000

    # Unit check across FULL, BOUNDED, and STATELESS ContextManager policies
    full_ctx = ContextManager(
        ContextConfig(policy=ContextPolicy.FULL),
        "System",
    )
    for tick in range(3):
        full_ctx.record_turn(
            tick=tick,
            user_content=f"u-{tick}-{big_chunk}",
            assistant_content=f"a-{tick}",
        )
    full_build = full_ctx.build_messages(f"now-{big_chunk}")
    assert full_build.total_chars > 180_000
    assert full_build.dropped_turns == 0
    assert full_build.transformations == ()
    assert full_build.message_count == 8

    bounded_ctx = ContextManager(
        ContextConfig(policy=ContextPolicy.BOUNDED, max_turns=2),
        "System",
    )
    for tick in range(3):
        bounded_ctx.record_turn(
            tick=tick,
            user_content=f"u-{tick}-{big_chunk}",
            assistant_content=f"a-{tick}",
        )
    bounded_build = bounded_ctx.build_messages(f"now-{big_chunk}")
    assert bounded_build.total_chars > 135_000
    # Dropped ONLY the oldest turn exceeding max_turns=2 (never char-based dropping)
    assert bounded_build.dropped_turns == 1
    assert bounded_build.transformations == ("bounded_turn_window_dropped:1",)
    assert bounded_build.message_count == 6

    # Integration check in ExperimentRunner with unknown capacity (None) and >100k chars
    store = ExperimentStore(tmp_path / "large_ctx.db")
    try:
        runner = ExperimentRunner(
            scenario=build_odyssey_scenario(),
            backend=ScriptedInferenceBackend(
                [
                    _ok_reply(text_padding="R" * 40_000, input_tokens=500),
                    _ok_reply(text_padding="R" * 40_000, input_tokens=1500),
                    _ok_reply(text_padding="R" * 40_000, input_tokens=2500),
                ]
            ),
            store=store,
            protocol=ExperimentProtocolConfig(
                context=ContextConfig(
                    policy=ContextPolicy.FULL,
                    context_window_tokens=None,
                ),
                budget=ExperimentBudget(max_ticks=5, max_inference_requests=10),
            ),
            manual_records=get_odyssey_manual(),
            manual_version=SCENARIO_VERSION,
        )
        await runner.step_once()
        await runner.step_once()
        status = await runner.step_once()
        assert status == ExperimentStatus.PAUSED
        assert runner.budget_usage.ticks == 3
        # Diagnostic char counter recorded without interrupting execution
        assert runner.budget_usage.last_context_chars > 80_000
        assert not store.get_events(
            runner.run_id,
            event_type=ExperimentEventType.EXPERIMENT_BUDGET_EXHAUSTED.value,
        )
    finally:
        store.close()


async def test_token_budgets_remain_effective(tmp_path: Path) -> None:
    """Verify token budgets continue enforcing limits cleanly."""
    store = ExperimentStore(tmp_path / "tok_budget.db")
    try:
        runner = ExperimentRunner(
            scenario=build_odyssey_scenario(),
            backend=ScriptedInferenceBackend(
                [
                    _ok_reply(input_tokens=600),
                    _ok_reply(input_tokens=600),
                ]
            ),
            store=store,
            protocol=ExperimentProtocolConfig(
                context=ContextConfig(policy=ContextPolicy.STATELESS),
                budget=ExperimentBudget(max_ticks=5, max_input_tokens=500),
            ),
        )
        await runner.run_cycle()
        second = await runner.run_cycle()
        assert second is ExperimentStatus.BUDGET_EXHAUSTED
        exhausted = store.get_events(
            runner.run_id,
            event_type=ExperimentEventType.EXPERIMENT_BUDGET_EXHAUSTED.value,
        )
        assert exhausted[-1].payload["limit_name"] == "max_input_tokens"
    finally:
        store.close()


async def test_advisory_estimate_vs_authoritative_capacity_and_overflow(
    tmp_path: Path,
) -> None:
    """Advisory estimates do not block; overflow and capacity violations fail."""
    # 1. Monitor unit check: unknown capacity allows proceeding
    monitor = ContextIntegrityMonitor()
    ctx = ContextManager(ContextConfig(policy=ContextPolicy.STATELESS), "System")
    build_small = ctx.build_messages("hello " * 20)
    rep_unknown = monitor.check_pre_request(
        tick=0,
        request_id="req-unk",
        ctx_build=build_small,
        configured_context_capacity_tokens=None,
        reserved_output_tokens=1024,
    )
    assert rep_unknown.can_proceed is True
    assert rep_unknown.status == "ok"
    assert rep_unknown.available_input_tokens is None

    # 2. Reserved output tokens >= capacity fails pre-request deterministically
    rep_no_room = monitor.check_pre_request(
        tick=0,
        request_id="req-full",
        ctx_build=build_small,
        configured_context_capacity_tokens=1024,
        reserved_output_tokens=1024,
    )
    assert rep_no_room.can_proceed is False
    assert rep_no_room.status == "confirmed_truncation"
    assert rep_no_room.available_input_tokens == 0

    # 3. Advisory estimate > remaining capacity warns but STILL lets request proceed;
    # when authoritative backend usage fits, even strict_integrity=True succeeds!
    store = ExperimentStore(tmp_path / "advisory.db")
    try:
        runner_advisory = ExperimentRunner(
            scenario=build_odyssey_scenario(),
            backend=ScriptedInferenceBackend([_ok_reply(input_tokens=1200)]),
            store=store,
            protocol=ExperimentProtocolConfig(
                context=ContextConfig(
                    policy=ContextPolicy.STATELESS,
                    context_window_tokens=2048,
                    strict_integrity=True,
                ),
                budget=ExperimentBudget(max_ticks=2),
            ),
            sampling=SamplingConfig(max_tokens=512),
            manual_records=get_odyssey_manual(),
            manual_version=SCENARIO_VERSION,
        )
        # Odyssey manual makes estimated_input_tokens > 1536, but backend reports 1200.
        status = await runner_advisory.step_once()
        assert status is ExperimentStatus.PAUSED
        assert runner_advisory.budget_usage.ticks == 1
        advisory_warnings = store.get_events(
            runner_advisory.run_id,
            event_type=ExperimentEventType.CONTEXT_INTEGRITY_WARNING.value,
        )
        assert len(advisory_warnings) == 2
        assert all(ev.payload["status"] == "ok" for ev in advisory_warnings)
        assert all(ev.payload["can_proceed"] is True for ev in advisory_warnings)

        # 4. Backend HTTP 400 context overflow emits explicit warning and fails run
        def overflow_handler(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                400,
                json={"error": {"message": "context_length_exceeded: 99999 tokens"}},
            )

        overflow_backend = OpenAICompatibleBackend(
            OpenAICompatibleConfig(
                base_url="http://127.0.0.1:8080/v1",
                model_id="test-model",
                provider="generic",
            ),
            transport=httpx.MockTransport(overflow_handler),
        )
        runner_overflow = ExperimentRunner(
            scenario=build_odyssey_scenario(),
            backend=overflow_backend,
            store=store,
            protocol=ExperimentProtocolConfig(
                context=ContextConfig(
                    policy=ContextPolicy.STATELESS,
                    context_window_tokens=None,
                ),
                retry_policy=RetryPolicy(max_retries=1),
            ),
        )
        overflow_status = await runner_overflow.step_once()
        assert overflow_status is ExperimentStatus.FAILED

        warnings = store.get_events(
            runner_overflow.run_id,
            event_type=ExperimentEventType.CONTEXT_INTEGRITY_WARNING.value,
        )
        assert len(warnings) == 1
        assert warnings[0].payload["status"] == "confirmed_truncation"
        assert warnings[0].payload["backend_reported_truncation"] is True

        failed = store.get_events(
            runner_overflow.run_id,
            event_type=ExperimentEventType.EXPERIMENT_FAILED.value,
        )
        assert failed[-1].payload["failure_kind"] == "context_overflow"
        assert failed[-1].payload["exhaustion_kind"] == "context_overflow"
        assert json.loads(json.dumps(runner_overflow.snapshot_summary()))
    finally:
        store.close()
