"""Tests for reasoning budgets, provider mappings, token accounting, and UI API."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from asl.events import ExperimentEventType, ExperimentManifest, ExperimentStore
from asl.experiments import (
    BudgetUsage,
    ExperimentBudget,
    ExperimentProtocolConfig,
    ExperimentRunner,
    ExperimentStatus,
    build_participant_response_format,
    validate_participant_response,
)
from asl.experiments.schemas import ParticipantResponse
from asl.inference import (
    InferenceCancelledError,
    InferenceConfigError,
    InferenceContextOverflowError,
    InferenceMessage,
    InferenceRequest,
    InferenceResult,
    OpenAICompatibleBackend,
    OpenAICompatibleConfig,
    SamplingConfig,
    ScriptedInferenceBackend,
    ScriptedReply,
    build_provider_completion_params,
)
from asl.scenarios.human import (
    SCENARIO_VERSION,
    build_odyssey_scenario,
    get_odyssey_manual,
)
from asl.server import create_app


def _valid_participant_json(*, hypothesis: str = "Nominal bus voltage.") -> str:
    """Return a valid structured ParticipantResponse JSON string."""
    return ParticipantResponse(
        observations_acknowledged=["bus voltage nominal"],
        hypotheses=[hypothesis],
        reported_rationale="All telemetry within nominal operating limits.",
        uncertainty=0.1,
    ).model_dump_json()


def _make_request(
    sampling: SamplingConfig,
    *,
    model_id: str = "qwen3.8-flash",
    structured: bool = False,
) -> InferenceRequest:
    """Construct an InferenceRequest for provider unit tests."""
    return InferenceRequest(
        request_id="req-reasoning-1",
        model_id=model_id,
        messages=(
            InferenceMessage(role="system", content="You operate Odyssey."),
            InferenceMessage(role="user", content="Observe tick 0."),
        ),
        sampling=sampling,
        response_schema=(
            build_participant_response_format(strict=True) if structured else None
        ),
    )


async def test_dashscope_and_openrouter_request_construction() -> None:
    """Verify exact wire payloads for DashScope, OpenRouter, and generic."""
    dashscope_payloads: list[dict[str, object]] = []
    openrouter_payloads: list[dict[str, object]] = []
    generic_payloads: list[dict[str, object]] = []

    def dashscope_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        dashscope_payloads.append(body)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": _valid_participant_json(),
                            "reasoning_content": "Analyzing solar generation.",
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 200,
                    "completion_tokens": 450,
                    "total_tokens": 650,
                    "completion_tokens_details": {"reasoning_tokens": 300},
                },
            },
        )

    def openrouter_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        openrouter_payloads.append(body)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": _valid_participant_json(),
                            "reasoning": "Checking radiator thermal balance.",
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 150,
                    "completion_tokens": 500,
                    "total_tokens": 650,
                    "prompt_tokens_details": {"cached_tokens": 64},
                    "completion_tokens_details": {"reasoning_tokens": 350},
                },
            },
        )

    def generic_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        generic_payloads.append(body)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": _valid_participant_json()},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 80,
                    "total_tokens": 200,
                },
            },
        )

    # 1. DashScope with budget + structured output
    ds_backend = OpenAICompatibleBackend(
        OpenAICompatibleConfig(
            base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
            model_id="qwen3.8-flash",
            provider="dashscope",
            native_structured_output=True,
        ),
        transport=httpx.MockTransport(dashscope_handler),
    )
    ds_sampling = SamplingConfig(
        reasoning_enabled=True,
        reasoning_budget_tokens=2048,
        max_completion_tokens=4096,
    )
    ds_result = await ds_backend.generate(_make_request(ds_sampling, structured=True))
    assert dashscope_payloads[0]["enable_thinking"] is True
    assert dashscope_payloads[0]["thinking_budget"] == 2048
    assert dashscope_payloads[0]["max_completion_tokens"] == 4096
    assert "max_tokens" not in dashscope_payloads[0]
    assert dashscope_payloads[0]["response_format"]["type"] == "json_schema"  # type: ignore[index]
    assert ds_result.usage.reasoning_tokens == 300
    assert ds_result.usage.answer_tokens == 150
    assert ds_result.usage.output_tokens == 450
    assert ds_result.usage.total_completion_tokens == 450
    assert ds_result.usage.total_tokens == 650

    # DashScope with effort instead of budget
    await ds_backend.generate(
        _make_request(
            SamplingConfig(
                reasoning_effort="high",
                max_completion_tokens=4096,
            )
        )
    )
    assert dashscope_payloads[1]["enable_thinking"] is True
    assert dashscope_payloads[1]["reasoning_effort"] == "high"
    assert "thinking_budget" not in dashscope_payloads[1]

    # 2. OpenRouter with reasoning object and max_tokens limit
    or_backend = OpenAICompatibleBackend(
        OpenAICompatibleConfig(
            base_url="https://openrouter.ai/api/v1",
            model_id="qwen/qwen3-next-80b-a3b-thinking",
            provider="openrouter",
            native_structured_output=True,
        ),
        transport=httpx.MockTransport(openrouter_handler),
    )
    or_result = await or_backend.generate(
        _make_request(
            SamplingConfig(
                reasoning_enabled=True,
                reasoning_budget_tokens=2048,
                max_completion_tokens=4096,
            ),
            model_id="qwen/qwen3-next-80b-a3b-thinking",
            structured=True,
        )
    )
    assert openrouter_payloads[0]["max_tokens"] == 4096
    assert openrouter_payloads[0]["reasoning"] == {
        "enabled": True,
        "max_tokens": 2048,
    }
    assert openrouter_payloads[0]["response_format"]["type"] == "json_schema"  # type: ignore[index]
    assert or_result.usage.cached_input_tokens == 64
    assert or_result.usage.reasoning_tokens == 350
    assert or_result.usage.answer_tokens == 150
    assert or_result.usage.output_tokens == 500

    # 3. Generic backend preserves legacy non-reasoning payload unchanged
    gen_backend = OpenAICompatibleBackend(
        OpenAICompatibleConfig(
            base_url="http://127.0.0.1:8080/v1",
            model_id="gemma-4-e2b",
            provider="generic",
        ),
        transport=httpx.MockTransport(generic_handler),
    )
    gen_result = await gen_backend.generate(
        _make_request(SamplingConfig(), model_id="gemma-4-e2b")
    )
    assert generic_payloads[0]["max_tokens"] == 1024
    assert "reasoning" not in generic_payloads[0]
    assert "enable_thinking" not in generic_payloads[0]
    assert gen_result.usage.reasoning_tokens is None
    assert gen_result.usage.answer_tokens is None
    assert gen_result.usage.output_tokens == 80


def test_incompatible_and_unsupported_reasoning_parameters_rejected() -> None:
    """Verify explicit rejection of invalid, mutually exclusive, or unsafe settings."""
    # Mutually exclusive reasoning_budget_tokens + reasoning_effort
    with pytest.raises(InferenceConfigError, match="mutually exclusive"):
        SamplingConfig(reasoning_budget_tokens=1024, reasoning_effort="medium")

    # Disabled reasoning + budget or effort
    with pytest.raises(InferenceConfigError, match="reasoning_enabled is False"):
        SamplingConfig(reasoning_enabled=False, reasoning_budget_tokens=1024)
    with pytest.raises(InferenceConfigError, match="reasoning_enabled is False"):
        SamplingConfig(reasoning_enabled=False, reasoning_effort="low")
    with pytest.raises(InferenceConfigError, match="reasoning_effort='none'"):
        SamplingConfig(reasoning_enabled=True, reasoning_effort="none")

    # Generic provider must reject reasoning controls rather than ignore them
    with pytest.raises(InferenceConfigError, match="does not support"):
        build_provider_completion_params(
            "generic",
            SamplingConfig(reasoning_enabled=True),
        )
    with pytest.raises(InferenceConfigError, match="does not support"):
        build_provider_completion_params(
            "generic",
            SamplingConfig(reasoning_budget_tokens=512, max_completion_tokens=1024),
        )

    # DashScope must reject unsupported effort levels such as 'minimal' or 'max'
    with pytest.raises(InferenceConfigError, match="Supported values"):
        build_provider_completion_params(
            "dashscope",
            SamplingConfig(reasoning_effort="minimal", max_completion_tokens=2048),
        )

    # Completion limit <= reasoning budget must be rejected
    with pytest.raises(InferenceConfigError, match="must exceed"):
        build_provider_completion_params(
            "dashscope",
            SamplingConfig(
                reasoning_budget_tokens=2048,
                max_completion_tokens=2048,
            ),
        )

    # Completion headroom below minimum structured answer reserve (< 128) rejected
    with pytest.raises(InferenceConfigError, match="at least 128 answer tokens"):
        build_provider_completion_params(
            "openrouter",
            SamplingConfig(
                reasoning_budget_tokens=2048,
                max_completion_tokens=2100,
            ),
        )

    # Invalid provider name rejected cleanly
    with pytest.raises(InferenceConfigError, match="Unknown OpenAI-compatible"):
        OpenAICompatibleConfig(
            base_url="http://127.0.0.1:8080/v1",
            provider="unknown_vendor",  # type: ignore[arg-type]
        )


async def test_streaming_reasoning_and_unavailable_counts_not_inferred() -> None:
    """Verify SSE reasoning streams, usage assembly, and uninferred missing tokens."""

    def sse_handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8"))
        assert body["stream"] is True
        assert body["enable_thinking"] is True
        assert body["thinking_budget"] == 2048
        assert body["max_completion_tokens"] == 4096
        answer = _valid_participant_json(hypothesis="Coolant nominal.")
        d1 = json.dumps({"choices": [{"delta": {"reasoning_content": "Step 1. "}}]})
        d2 = json.dumps({"choices": [{"delta": {"reasoning_content": "Step 2."}}]})
        d3 = json.dumps({"choices": [{"delta": {"content": answer[:25]}}]})
        d4 = json.dumps({"choices": [{"delta": {"content": answer[25:]}}]})
        lines = [
            f"data: {d1}",
            f"data: {d2}",
            f"data: {d3}",
            f"data: {d4}",
            (
                "data: "
                + json.dumps(
                    {
                        "choices": [{"delta": {}, "finish_reason": "stop"}],
                        "usage": {
                            "prompt_tokens": 300,
                            "completion_tokens": 1100,
                            "total_tokens": 1400,
                            "completion_tokens_details": {"reasoning_tokens": 900},
                        },
                    }
                )
            ),
            "data: [DONE]",
        ]
        return httpx.Response(
            200,
            content=("\n".join(lines) + "\n").encode("utf-8"),
            headers={"content-type": "text/event-stream"},
        )

    backend = OpenAICompatibleBackend(
        OpenAICompatibleConfig(
            base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
            model_id="qwen3.8-flash",
            provider="dashscope",
        ),
        transport=httpx.MockTransport(sse_handler),
    )
    req = _make_request(
        SamplingConfig(
            reasoning_enabled=True,
            reasoning_budget_tokens=2048,
            max_completion_tokens=4096,
        )
    )
    reason_deltas: list[str] = []
    final: InferenceResult | None = None
    async for chunk, res in backend.generate_stream(req):
        if chunk.delta_reasoning:
            reason_deltas.append(chunk.delta_reasoning)
        if res is not None:
            final = res

    assert "".join(reason_deltas) == "Step 1. Step 2."
    assert final is not None
    assert final.reasoning_text == "Step 1. Step 2."
    assert final.usage.input_tokens == 300
    assert final.usage.reasoning_tokens == 900
    assert final.usage.answer_tokens == 200
    assert final.usage.output_tokens == 1100
    assert final.usage.total_tokens == 1400

    # If reasoning text is returned WITHOUT reasoning_tokens in usage, leave None.
    def no_reasoning_usage_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": _valid_participant_json(),
                            "reasoning_content": "Long internal chain of thought...",
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 50,
                    "total_tokens": 150,
                },
            },
        )

    no_detail_backend = OpenAICompatibleBackend(
        OpenAICompatibleConfig(
            base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
            model_id="qwen3.8-flash",
            provider="dashscope",
        ),
        transport=httpx.MockTransport(no_reasoning_usage_handler),
    )
    no_detail_res = await no_detail_backend.generate(_make_request(SamplingConfig()))
    assert no_detail_res.reasoning_text == "Long internal chain of thought..."
    assert no_detail_res.usage.reasoning_tokens is None
    assert no_detail_res.usage.answer_tokens is None
    assert no_detail_res.usage.output_tokens == 50


async def test_exhaustion_classification_retries_and_cancellation(
    tmp_path: Path,
) -> None:
    """Distinguish reasoning exhaustion, truncation, overflow, and run budget."""
    # 1. Direct unit checks on validate_participant_response
    r_exhausted = validate_participant_response(
        "",
        finish_reason="length",
        reasoning_text="Thinking through bus margins until cut off...",
        reasoning_tokens=4096,
        reasoning_budget_tokens=2048,
    )
    assert r_exhausted.failure_kind == "reasoning_budget_exhausted"

    r_truncated = validate_participant_response(
        '{"observations_acknowledged": ["ok"',
        finish_reason="length",
        reasoning_text="Brief thought",
        reasoning_tokens=100,
    )
    assert r_truncated.failure_kind == "truncated"

    r_overflow = validate_participant_response(
        "",
        finish_reason="context_length_exceeded",
    )
    assert r_overflow.failure_kind == "context_overflow"

    # 2. HTTP 400 context overflow mapped cleanly to InferenceContextOverflowError
    overflow_backend = OpenAICompatibleBackend(
        OpenAICompatibleConfig(
            base_url="https://openrouter.ai/api/v1",
            model_id="qwen/qwen3-next-80b-a3b-thinking",
            provider="openrouter",
        ),
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                400,
                json={"error": {"message": "context_length_exceeded: 9000 tokens"}},
            )
        ),
    )
    with pytest.raises(InferenceContextOverflowError):
        await overflow_backend.generate(_make_request(SamplingConfig()))

    # 3. Reasoning exhaustion on attempt 0 triggers retry and succeeds on attempt 1
    store = ExperimentStore(tmp_path / "exhaustion.db")
    try:
        scenario = build_odyssey_scenario()
        retry_backend = ScriptedInferenceBackend(
            replies=(
                ScriptedReply(
                    text="",
                    reasoning="Very long chain of thought...",
                    finish_reason="length",
                    input_tokens=200,
                    output_tokens=1024,
                    reasoning_tokens=1024,
                ),
                ScriptedReply(
                    text=_valid_participant_json(hypothesis="Recovered JSON."),
                    reasoning="Concise thought.",
                    finish_reason="stop",
                    input_tokens=220,
                    output_tokens=600,
                    reasoning_tokens=400,
                ),
            ),
            native_structured_output=True,
        )
        runner = ExperimentRunner(
            scenario=scenario,
            backend=retry_backend,
            store=store,
            protocol=ExperimentProtocolConfig(
                budget=ExperimentBudget(max_ticks=5, max_inference_requests=10),
            ),
            sampling=SamplingConfig(
                reasoning_enabled=True,
                reasoning_budget_tokens=2048,
                max_completion_tokens=4096,
            ),
            model_id="qwen3.8-flash",
        )
        status = await runner.run_cycle()
        assert status == ExperimentStatus.PAUSED or status == ExperimentStatus.CREATED
        # Verify events distinguish reasoning_budget_exhausted and accumulate without
        # double-counting completion tokens.
        events = store.get_events(runner.run_id)
        parse_failed = [
            ev
            for ev in events
            if ev.event_type == ExperimentEventType.PARTICIPANT_PARSE_FAILED
        ]
        assert len(parse_failed) == 1
        assert parse_failed[0].payload["failure_kind"] == "reasoning_budget_exhausted"
        assert (
            parse_failed[0].payload["exhaustion_kind"] == "reasoning_budget_exhausted"
        )
        assert runner.budget_usage.reasoning_tokens == 1424
        assert runner.budget_usage.answer_tokens == 200
        assert runner.budget_usage.output_tokens == 1624
        assert runner.budget_usage.total_tokens == 2044

        # 4. max_reasoning_tokens experiment budget exhaustion
        budget_backend = ScriptedInferenceBackend(
            replies=(
                ScriptedReply(
                    text=_valid_participant_json(),
                    reasoning="Thought 1",
                    input_tokens=100,
                    output_tokens=700,
                    reasoning_tokens=600,
                ),
            )
        )
        budget_runner = ExperimentRunner(
            scenario=scenario,
            backend=budget_backend,
            store=store,
            protocol=ExperimentProtocolConfig(
                budget=ExperimentBudget(
                    max_ticks=5,
                    max_inference_requests=10,
                    max_reasoning_tokens=500,
                )
            ),
            sampling=SamplingConfig(
                reasoning_enabled=True,
                reasoning_budget_tokens=1024,
                max_completion_tokens=2048,
            ),
        )
        await budget_runner.run_cycle()
        second = await budget_runner.run_cycle()
        assert second == ExperimentStatus.BUDGET_EXHAUSTED
        b_events = store.get_events(
            budget_runner.run_id,
            event_type=ExperimentEventType.EXPERIMENT_BUDGET_EXHAUSTED.value,
        )
        assert b_events[-1].payload["limit_name"] == "max_reasoning_tokens"
        assert b_events[-1].payload["exhaustion_kind"] == "experiment_budget_exhausted"
    finally:
        store.close()

    # 5. Cancellation preserved cleanly during delayed reasoning stream
    slow_backend = ScriptedInferenceBackend(
        replies=(
            ScriptedReply(
                chunks=('{"ok":', "1}"),
                reasoning="Thinking...",
                chunk_delay_s=0.05,
            ),
        )
    )
    cancel_evt = asyncio.Event()
    chunks_seen: list[str] = []
    with pytest.raises(InferenceCancelledError):
        async for chunk, _ in slow_backend.generate_stream(
            _make_request(
                SamplingConfig(
                    reasoning_enabled=True,
                    reasoning_budget_tokens=2048,
                    max_completion_tokens=4096,
                )
            ),
            cancel_event=cancel_evt,
        ):
            chunks_seen.append(chunk.delta_reasoning or chunk.delta_text)
            cancel_evt.set()
    assert len(chunks_seen) == 1


def test_historical_manifest_and_budget_backwards_compatibility() -> None:
    """Verify legacy manifests and BudgetUsage records deserialize cleanly."""
    legacy_manifest = ExperimentManifest.model_validate(
        {
            "run_id": "legacy-run-1",
            "protocol_id": "odyssey_cognitive_v1",
            "protocol_version": "1.0.0",
            "scenario_id": "odyssey_human_spacecraft",
            "scenario_version": "1.1.0",
            "scenario_compatibility_id": "compat-123",
            "simulation_seed": 42,
            "backend_name": "openai_compatible",
            "backend_version": "1.0.0",
        }
    )
    assert legacy_manifest.backend_provider == "generic"
    assert legacy_manifest.reasoning_config == {}

    legacy_budget = BudgetUsage.model_validate(
        {
            "ticks": 5,
            "actions": 2,
            "inference_requests": 5,
            "input_tokens": 1000,
            "output_tokens": 300,
            "last_context_chars": 2000,
            "execution_seconds": 1.2,
        }
    )
    assert legacy_budget.reasoning_tokens == 0
    assert legacy_budget.answer_tokens == 0
    assert legacy_budget.total_tokens == 0


async def test_qwen38_flash_odyssey_acceptance_scenario(tmp_path: Path) -> None:
    """Run Odyssey with DashScope Qwen 3.8 Flash 2048/4096 config and verify logs."""
    sent_payloads: list[dict[str, object]] = []

    def qwen_handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET" and req.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "qwen3.8-flash"}]})
        payload = json.loads(req.content.decode("utf-8"))
        sent_payloads.append(payload)
        answer = _valid_participant_json(hypothesis="Solar and battery nominal.")
        lines = [
            "data: "
            + json.dumps(
                {"choices": [{"delta": {"reasoning_content": "Evaluating SoC."}}]}
            ),
            "data: " + json.dumps({"choices": [{"delta": {"content": answer}}]}),
            (
                "data: "
                + json.dumps(
                    {
                        "choices": [{"delta": {}, "finish_reason": "stop"}],
                        "usage": {
                            "prompt_tokens": 512,
                            "completion_tokens": 1400,
                            "total_tokens": 1912,
                            "completion_tokens_details": {"reasoning_tokens": 1200},
                        },
                    }
                )
            ),
            "data: [DONE]",
        ]
        return httpx.Response(
            200,
            content=("\n".join(lines) + "\n").encode("utf-8"),
            headers={"content-type": "text/event-stream"},
        )

    store = ExperimentStore(tmp_path / "qwen_acceptance.db")
    try:
        backend = OpenAICompatibleBackend(
            OpenAICompatibleConfig(
                base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                model_id="qwen3.8-flash",
                provider="dashscope",
                native_structured_output=True,
            ),
            transport=httpx.MockTransport(qwen_handler),
        )
        runner = ExperimentRunner(
            scenario=build_odyssey_scenario(),
            backend=backend,
            store=store,
            protocol=ExperimentProtocolConfig(
                budget=ExperimentBudget(
                    max_ticks=5,
                    max_inference_requests=10,
                    max_reasoning_tokens=3000,
                    max_output_tokens=5000,
                )
            ),
            sampling=SamplingConfig(
                temperature=0.2,
                top_p=0.95,
                max_tokens=1024,
                max_completion_tokens=4096,
                reasoning_enabled=True,
                reasoning_budget_tokens=2048,
            ),
            model_id="qwen3.8-flash",
            manual_records=get_odyssey_manual(),
            manual_version=SCENARIO_VERSION,
        )
        await runner.step_once()
        await runner.step_once()

        assert len(sent_payloads) == 2
        assert sent_payloads[0]["enable_thinking"] is True
        assert sent_payloads[0]["thinking_budget"] == 2048
        assert sent_payloads[0]["max_completion_tokens"] == 4096

        # Export manifest and JSONL and verify provenance & independent counts
        manifest_path, events_path = store.export_experiment(
            runner.run_id, tmp_path / "exports"
        )
        exported_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert exported_manifest["backend_provider"] == "dashscope"
        assert (
            exported_manifest["reasoning_config"]["effective_reasoning_budget_tokens"]
            == 2048
        )
        assert (
            exported_manifest["reasoning_config"]["effective_completion_limit_tokens"]
            == 4096
        )
        assert (
            exported_manifest["reasoning_config"]["reserved_answer_headroom_tokens"]
            == 2048
        )

        event_lines = [
            json.loads(line)
            for line in events_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        completed = [
            ev
            for ev in event_lines
            if ev["event_type"] == ExperimentEventType.INFERENCE_COMPLETED.value
        ]
        assert len(completed) == 2
        assert completed[0]["payload"]["usage"]["reasoning_tokens"] == 1200
        assert completed[0]["payload"]["usage"]["answer_tokens"] == 200
        assert completed[0]["payload"]["usage"]["output_tokens"] == 1400
        assert completed[0]["payload"]["reasoning_text"] == "Evaluating SoC."

        # Two ticks: 2400 reasoning tokens + 400 answer tokens = 2800 completion
        assert runner.budget_usage.reasoning_tokens == 2400
        assert runner.budget_usage.answer_tokens == 400
        assert runner.budget_usage.output_tokens == 2800
    finally:
        store.close()


def test_server_provider_profiles_and_validation(tmp_path: Path) -> None:
    """Verify /api/backends/providers and HTTP 400 validation for reasoning config."""
    app = create_app(
        db_path=tmp_path / "srv.db",
        export_dir=tmp_path / "exports",
    )
    with TestClient(app) as client:
        providers_res = client.get("/api/backends/providers")
        assert providers_res.status_code == 200
        provider_ids = {p["provider_id"] for p in providers_res.json()["providers"]}
        assert provider_ids == {"generic", "dashscope", "openrouter"}

        # Reject generic provider with reasoning controls via HTTP 400
        bad_exp = client.post(
            "/api/experiments",
            json={
                "scenario_id": "odyssey_human_spacecraft",
                "backend": {
                    "backend_type": "openai_compatible",
                    "provider": "generic",
                    "base_url": "http://127.0.0.1:8080/v1",
                    "model_id": "gemma-4-e2b",
                },
                "sampling": {
                    "reasoning_enabled": True,
                    "reasoning_budget_tokens": 2048,
                    "max_completion_tokens": 4096,
                },
            },
        )
        assert bad_exp.status_code == 400
        assert "does not support" in bad_exp.json()["detail"]

        # Accept DashScope Qwen 3.8 Flash 2048/4096 configuration
        good_exp = client.post(
            "/api/experiments",
            json={
                "scenario_id": "odyssey_human_spacecraft",
                "backend": {
                    "backend_type": "openai_compatible",
                    "provider": "dashscope",
                    "base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                    "model_id": "qwen3.8-flash",
                    "native_structured_output": True,
                },
                "sampling": {
                    "max_tokens": 1024,
                    "max_completion_tokens": 4096,
                    "reasoning_enabled": True,
                    "reasoning_budget_tokens": 2048,
                },
                "protocol": {
                    "budget": {
                        "max_ticks": 10,
                        "max_reasoning_tokens": 20000,
                        "max_output_tokens": 40000,
                    }
                },
            },
        )
        assert good_exp.status_code == 200
        manifest = good_exp.json()["manifest"]
        assert manifest["backend_provider"] == "dashscope"
        assert manifest["reasoning_config"]["effective_reasoning_budget_tokens"] == 2048
        assert manifest["reasoning_config"]["effective_completion_limit_tokens"] == 4096
