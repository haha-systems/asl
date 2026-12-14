"""Tests for the backend-independent inference interface and backends."""

import asyncio
import json

import httpx
import pytest

from asl.inference import (
    InferenceBackend,
    InferenceCancelledError,
    InferenceConnectionError,
    InferenceMessage,
    InferenceRequest,
    InferenceResponseError,
    InferenceResult,
    InferenceSchemaError,
    JsonSchemaResponseFormat,
    OpenAICompatibleBackend,
    OpenAICompatibleConfig,
    SamplingConfig,
    ScriptedInferenceBackend,
    ScriptedReply,
)


def _sample_request(request_id: str = "req-1") -> InferenceRequest:
    """Create a minimal InferenceRequest for tests."""
    return InferenceRequest(
        request_id=request_id,
        model_id="gemma-4-e2b",
        messages=(
            InferenceMessage(role="system", content="You are an operator."),
            InferenceMessage(role="user", content="Observe tick 0."),
        ),
        sampling=SamplingConfig(temperature=0.1, max_tokens=256, seed=7),
    )


async def test_scripted_backend_streaming_errors_and_cancellation() -> None:
    """Verify scripted streaming assembly, delays, errors, and cancellation."""
    backend = ScriptedInferenceBackend(
        replies=(
            ScriptedReply(
                chunks=('{"hypotheses":', ' ["nominal"]}'),
                reasoning="Checking bus voltage.",
                input_tokens=120,
                output_tokens=18,
            ),
            ScriptedReply(error=InferenceConnectionError("Simulated disconnect")),
            ScriptedReply(
                chunks=("part1", "part2", "part3"),
                chunk_delay_s=0.05,
            ),
        ),
        model_id="gemma-4-e2b-scripted",
    )
    assert isinstance(backend, InferenceBackend)
    status = await backend.check_availability()
    assert status.available is True
    assert status.models[0].model_id == "gemma-4-e2b-scripted"
    assert status.capabilities.streaming is True
    assert status.capabilities.hidden_states is False

    # 1. Streamed assembly with reasoning and token usage.
    received_text: list[str] = []
    final: InferenceResult | None = None
    async for chunk, result in backend.generate_stream(_sample_request("req-a")):
        if chunk.delta_text:
            received_text.append(chunk.delta_text)
        if result is not None:
            final = result

    assert "".join(received_text) == '{"hypotheses": ["nominal"]}'
    assert final is not None
    assert final.raw_text == '{"hypotheses": ["nominal"]}'
    assert final.reasoning_text == "Checking bus voltage."
    assert final.usage.input_tokens == 120
    assert final.usage.output_tokens == 18
    assert final.usage.source == "backend_reported"
    assert final.metrics.time_to_first_token_ms is not None

    # 2. Simulated inference error.
    with pytest.raises(InferenceConnectionError, match="Simulated disconnect"):
        await backend.generate(_sample_request("req-b"))

    # 3. Cooperative cancellation mid-stream.
    cancel_event = asyncio.Event()
    chunks_before_cancel: list[str] = []
    with pytest.raises(InferenceCancelledError):
        async for chunk, _ in backend.generate_stream(
            _sample_request("req-c"),
            cancel_event=cancel_event,
        ):
            if chunk.delta_text:
                chunks_before_cancel.append(chunk.delta_text)
                cancel_event.set()
    assert chunks_before_cancel == ["part1"]


async def test_openai_compatible_backend_discovery_stream_and_fallback() -> None:
    """Verify OpenAI-compatible HTTP client via MockTransport."""
    seen_auth_headers: list[str | None] = []
    seen_payloads: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth_headers.append(request.headers.get("authorization"))
        if request.method == "GET" and request.url.path == "/v1/models":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "gemma-4-e2b",
                            "owned_by": "mlx-lm",
                            "context_length": 32768,
                        }
                    ]
                },
            )
        if request.method == "POST" and request.url.path == "/v1/chat/completions":
            body = json.loads(request.content.decode("utf-8"))
            seen_payloads.append(body)
            if body.get("stream") and "stream_options" in body:
                # Simulate a server that rejects stream_options.
                return httpx.Response(
                    400,
                    json={"error": "stream_options unsupported"},
                )
            if body.get("stream"):
                sse = (
                    'data: {"choices":[{"delta":{"reasoning_content":"think "}}]}\n\n'
                    'data: {"choices":[{"delta":{"content":"{\\"abstain\\": "}}]}\n\n'
                    'data: {"choices":[{"delta":{"content":"true}"},'
                    '"finish_reason":"stop"}]}\n\n'
                    'data: {"choices":[],"usage":{"prompt_tokens":50,'
                    '"completion_tokens":10,"total_tokens":60}}\n\n'
                    "data: [DONE]\n\n"
                )
                return httpx.Response(
                    200,
                    content=sse.encode("utf-8"),
                    headers={"content-type": "text/event-stream"},
                )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"content": '{"abstain": true}'},
                            "finish_reason": "stop",
                        }
                    ],
                },
            )
        return httpx.Response(404)

    config = OpenAICompatibleConfig(
        base_url="http://127.0.0.1:8080",
        model_id="gemma-4-e2b",
        api_key="super-secret-key",
    )
    sanitized = config.sanitized_dict()
    assert "api_key" not in sanitized
    assert sanitized["has_api_key"] is True

    backend = OpenAICompatibleBackend(
        config,
        transport=httpx.MockTransport(handler),
    )
    status = await backend.check_availability()
    assert status.available is True
    assert status.endpoint == "http://127.0.0.1:8080/v1"
    assert status.models[0].model_id == "gemma-4-e2b"
    assert status.models[0].context_length == 32768

    # Non-streaming generate without usage reports unavailable rather than inventing.
    gen_res = await backend.generate(_sample_request("req-gen"))
    assert gen_res.raw_text == '{"abstain": true}'
    assert gen_res.usage.source == "unavailable"
    assert gen_res.metrics.tokens_per_second is None

    # Streaming falls back gracefully when stream_options is rejected.
    streamed: list[str] = []
    stream_res: InferenceResult | None = None
    async for chunk, res in backend.generate_stream(_sample_request("req-stream")):
        if chunk.delta_text:
            streamed.append(chunk.delta_text)
        if res is not None:
            stream_res = res

    assert "".join(streamed) == '{"abstain": true}'
    assert stream_res is not None
    assert stream_res.reasoning_text == "think "
    assert stream_res.usage.input_tokens == 50
    assert stream_res.usage.output_tokens == 10
    assert stream_res.usage.source == "backend_reported"
    assert seen_auth_headers[0] == "Bearer super-secret-key"
    assert "stream_options" in seen_payloads[1]
    assert "stream_options" not in seen_payloads[2]


async def test_openai_compatible_backend_handles_unavailable_and_malformed() -> None:
    """Verify connection errors and malformed SSE payloads raise explicit errors."""

    def failing_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    unreachable = OpenAICompatibleBackend(
        OpenAICompatibleConfig(base_url="http://127.0.0.1:9999/v1"),
        transport=httpx.MockTransport(failing_handler),
    )
    status = await unreachable.check_availability()
    assert status.available is False
    assert status.error is not None

    def bad_sse_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"data: {not-valid-json\n\n")

    bad_backend = OpenAICompatibleBackend(
        OpenAICompatibleConfig(base_url="http://127.0.0.1:8080/v1"),
        transport=httpx.MockTransport(bad_sse_handler),
    )
    with pytest.raises(InferenceResponseError, match="Malformed JSON"):
        async for _chunk, _res in bad_backend.generate_stream(_sample_request("bad")):
            pass


async def test_native_structured_output_payload_streaming_and_rejections() -> None:
    """Verify native json_schema payloads, streaming, and explicit schema errors."""
    schema_format = JsonSchemaResponseFormat(
        name="participant_response",
        schema={
            "type": "object",
            "properties": {"abstain": {"type": "boolean"}},
            "required": ["abstain"],
            "additionalProperties": False,
        },
        strict=True,
    )
    seen_payloads: list[dict[str, object]] = []
    structured_payload = {
        "observations_acknowledged": ["obs-0"],
        "hypotheses": ["Pump flow is low"],
        "reported_rationale": "Adjust scrubber rate.",
        "predictions": [
            {
                "component_id": "habitat",
                "property_name": "co2_fraction",
                "kind": "directional",
                "expected_value": "down",
                "horizon_ticks": 2,
                "confidence": 0.9,
                "target_id": None,
            }
        ],
        "uncertainty": 0.1,
        "requested_action": {
            "component_id": "co2_scrubber",
            "action_name": "set_scrub_rate",
            "parameters": [{"name": "scrub_setting", "value": 0.8}],
        },
        "belief_revisions": [],
        "abstain": False,
    }
    encoded_structured = json.dumps(structured_payload)

    def ok_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_payloads.append(body)
        if body.get("stream") and "stream_options" in body:
            return httpx.Response(400, json={"error": "stream_options unsupported"})
        if body.get("stream"):
            half = len(encoded_structured) // 2
            c1 = json.dumps(
                {"choices": [{"delta": {"content": encoded_structured[:half]}}]}
            )
            c2 = json.dumps(
                {
                    "choices": [
                        {
                            "delta": {"content": encoded_structured[half:]},
                            "finish_reason": "stop",
                        }
                    ]
                }
            )
            sse = f"data: {c1}\n\ndata: {c2}\n\ndata: [DONE]\n\n"
            return httpx.Response(
                200,
                content=sse.encode("utf-8"),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": encoded_structured},
                        "finish_reason": "stop",
                    }
                ]
            },
        )

    prompt_cfg = OpenAICompatibleConfig(
        base_url="http://127.0.0.1:1234/v1",
        model_id="gemma-4-e2b",
        native_structured_output=False,
    )
    prompt_backend = OpenAICompatibleBackend(
        prompt_cfg,
        transport=httpx.MockTransport(ok_handler),
    )
    assert prompt_backend.capabilities().native_structured_output is False
    req_with_schema = InferenceRequest(
        request_id="req-structured",
        model_id="gemma-4-e2b",
        messages=_sample_request().messages,
        sampling=SamplingConfig(temperature=0.1, max_tokens=256),
        response_schema=schema_format,
    )
    assert "response_format" not in prompt_backend._build_chat_payload(
        req_with_schema,
        stream=False,
    )

    native_cfg = OpenAICompatibleConfig(
        base_url="http://127.0.0.1:1234/v1",
        model_id="gemma-4-e2b",
        native_structured_output=True,
    )
    assert native_cfg.sanitized_dict()["native_structured_output"] is True
    native_backend = OpenAICompatibleBackend(
        native_cfg,
        transport=httpx.MockTransport(ok_handler),
    )
    assert native_backend.capabilities().native_structured_output is True

    # Non-streaming supplies response_format.type == "json_schema".
    res = await native_backend.generate(req_with_schema)
    assert json.loads(res.raw_text) == structured_payload
    assert seen_payloads[-1]["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "participant_response",
            "strict": True,
            "schema": schema_format.schema,
        },
    }

    # Streaming preserves response_format even when retrying without stream_options.
    stream_res: InferenceResult | None = None
    async for _chunk, final in native_backend.generate_stream(req_with_schema):
        if final is not None:
            stream_res = final
    assert stream_res is not None
    assert json.loads(stream_res.raw_text) == structured_payload
    assert "response_format" in seen_payloads[-1]

    # Server schema rejection must raise InferenceSchemaError with zero silent fallback.
    reject_payloads: list[dict[str, object]] = []

    def reject_handler(request: httpx.Request) -> httpx.Response:
        reject_payloads.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            400,
            json={"error": "Unsupported response_format json_schema"},
        )

    reject_backend = OpenAICompatibleBackend(
        native_cfg,
        transport=httpx.MockTransport(reject_handler),
    )
    with pytest.raises(InferenceSchemaError, match="rejected response schema"):
        await reject_backend.generate(req_with_schema)
    assert len(reject_payloads) == 1

    with pytest.raises(InferenceSchemaError, match="rejected response schema"):
        async for _chunk, _final in reject_backend.generate_stream(req_with_schema):
            pass
    # Only one streaming attempt occurred; never fell back without response_format.
    assert len(reject_payloads) == 2

    # Scripted backend exposes configurable native_structured_output capability.
    scripted_native = ScriptedInferenceBackend(
        replies=(ScriptedReply(text='{"abstain": true}'),),
        native_structured_output=True,
    )
    assert scripted_native.capabilities().native_structured_output is True
