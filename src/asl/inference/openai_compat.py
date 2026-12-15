"""OpenAI-compatible HTTP inference backend for local and remote servers."""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx

from asl.inference.providers import (
    build_provider_completion_params,
    get_provider_profile,
)
from asl.inference.types import (
    BackendCapabilities,
    BackendStatus,
    InferenceCancelledError,
    InferenceConnectionError,
    InferenceContextOverflowError,
    InferenceMetrics,
    InferenceRequest,
    InferenceResponseError,
    InferenceResult,
    InferenceSchemaError,
    InferenceTimeoutError,
    ModelInfo,
    OpenAIProvider,
    StreamChunk,
    TokenUsage,
)


def _normalize_api_base(base_url: str) -> str:
    """Normalize an OpenAI-compatible base URL so endpoints resolve reliably."""
    cleaned = base_url.strip().rstrip("/")
    if not cleaned:
        raise ValueError("base_url must be a non-empty URL.")
    if cleaned.endswith("/v1") or "/v1/" in cleaned:
        return cleaned
    return f"{cleaned}/v1"


@dataclass(frozen=True, slots=True)
class OpenAICompatibleConfig:
    """Configuration for an OpenAI-compatible HTTP inference server."""

    base_url: str
    model_id: str = ""
    api_key: str | None = None
    timeout_s: float = 60.0
    context_limit_tokens: int | None = None
    native_structured_output: bool = False
    provider: OpenAIProvider = "generic"

    def __post_init__(self) -> None:
        """Validate provider profile selection eagerly."""
        get_provider_profile(self.provider)

    def sanitized_dict(self) -> dict[str, object]:
        """Return configuration without exposing any secret API credentials."""
        return {
            "provider": self.provider,
            "base_url": self.base_url,
            "model_id": self.model_id,
            "has_api_key": bool(self.api_key),
            "timeout_s": self.timeout_s,
            "context_limit_tokens": self.context_limit_tokens,
            "native_structured_output": self.native_structured_output,
        }


_SCHEMA_REJECTION_KEYWORDS: tuple[str, ...] = (
    "response_format",
    "json_schema",
    "schema",
    "grammar",
    "structured",
    "additionalproperties",
)


def _is_schema_rejection(
    status_code: int,
    error_body: str,
    *,
    has_response_format: bool,
    after_stream_retry: bool = False,
) -> bool:
    """Return True when HTTP 400/422 indicates response schema rejection."""
    if not has_response_format or status_code not in (400, 422):
        return False
    lowered = error_body.lower()
    if any(keyword in lowered for keyword in _SCHEMA_REJECTION_KEYWORDS):
        return True
    if after_stream_retry and "stream_options" not in lowered:
        return True
    return status_code == 422 and "stream_options" not in lowered


def _parse_model_entry(entry: object) -> ModelInfo | None:
    """Parse one entry from GET /models into ModelInfo."""
    if not isinstance(entry, dict):
        return None
    model_id = entry.get("id")
    if not isinstance(model_id, str) or not model_id.strip():
        return None
    owned_by = entry.get("owned_by")
    context_length = entry.get("context_length")
    if not isinstance(context_length, int) or isinstance(context_length, bool):
        max_ctx = entry.get("max_model_len")
        context_length = (
            max_ctx
            if isinstance(max_ctx, int) and not isinstance(max_ctx, bool)
            else None
        )
    quantization = entry.get("quantization")
    precision = entry.get("precision")
    revision = entry.get("revision")
    return ModelInfo(
        model_id=model_id,
        owned_by=owned_by if isinstance(owned_by, str) else None,
        context_length=context_length,
        quantization=quantization if isinstance(quantization, str) else None,
        precision=precision if isinstance(precision, str) else None,
        revision=revision if isinstance(revision, str) else None,
    )


_CONTEXT_OVERFLOW_KEYWORDS: tuple[str, ...] = (
    "context_length_exceeded",
    "maximum context length",
    "prompt is too long",
    "prompt_too_long",
    "too many tokens",
    "context window",
)


def _is_context_overflow(status_code: int, error_body: str) -> bool:
    """Return True when HTTP 400/413/422 signals context length overflow."""
    if status_code not in (400, 413, 422):
        return False
    lowered = error_body.lower()
    return any(keyword in lowered for keyword in _CONTEXT_OVERFLOW_KEYWORDS)


def _is_int(value: object) -> int | None:
    """Return int if value is a non-boolean int, else None."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _extract_usage(payload: dict[str, object]) -> TokenUsage:
    """Extract backend-reported token usage without double-counting reasoning."""
    usage_raw = payload.get("usage")
    if not isinstance(usage_raw, dict):
        return TokenUsage(source="unavailable")

    in_tok = _is_int(usage_raw.get("prompt_tokens"))
    out_tok = _is_int(usage_raw.get("completion_tokens"))
    tot_tok = _is_int(usage_raw.get("total_tokens"))

    cached_tok: int | None = None
    prompt_details = usage_raw.get("prompt_tokens_details")
    if isinstance(prompt_details, dict):
        cached_tok = _is_int(prompt_details.get("cached_tokens"))
    if cached_tok is None:
        for alt_key in ("prompt_cache_hit_tokens", "cached_tokens"):
            cached_tok = _is_int(usage_raw.get(alt_key))
            if cached_tok is not None:
                break

    reasoning_tok: int | None = None
    explicit_answer_tok: int | None = None
    completion_details = usage_raw.get("completion_tokens_details")
    if isinstance(completion_details, dict):
        reasoning_tok = _is_int(completion_details.get("reasoning_tokens"))
        explicit_answer_tok = _is_int(completion_details.get("answer_tokens"))
    if reasoning_tok is None:
        reasoning_tok = _is_int(usage_raw.get("reasoning_tokens"))
    if explicit_answer_tok is None:
        explicit_answer_tok = _is_int(usage_raw.get("answer_tokens"))

    if explicit_answer_tok is not None:
        answer_tok: int | None = explicit_answer_tok
        if out_tok is None and reasoning_tok is not None:
            out_tok = reasoning_tok + explicit_answer_tok
    elif out_tok is not None and reasoning_tok is not None:
        # DashScope and OpenRouter report reasoning_tokens inside completion_tokens.
        answer_tok = max(0, out_tok - reasoning_tok)
    else:
        answer_tok = None

    if (
        in_tok is None
        and out_tok is None
        and tot_tok is None
        and reasoning_tok is None
        and answer_tok is None
    ):
        return TokenUsage(source="unavailable")

    return TokenUsage(
        input_tokens=in_tok,
        output_tokens=out_tok,
        total_tokens=tot_tok,
        cached_input_tokens=cached_tok,
        reasoning_tokens=reasoning_tok,
        answer_tokens=answer_tok,
        source="backend_reported",
    )


def _extract_prompt_truncated(
    payload: dict[str, object],
    finish_reason: str | None,
) -> bool:
    """Return True when backend metadata explicitly signals prompt truncation."""
    if payload.get("truncated") is True or payload.get("prompt_truncated") is True:
        return True
    timings = payload.get("timings")
    if isinstance(timings, dict) and timings.get("truncated") is True:
        return True
    return finish_reason is not None and finish_reason.strip().lower() in (
        "context_length_exceeded",
        "prompt_too_long",
    )


class OpenAICompatibleBackend:
    """OpenAI-compatible HTTP client supporting local and remote servers."""

    def __init__(
        self,
        config: OpenAICompatibleConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """Initialize the OpenAI-compatible backend client."""
        self._config = config
        self._api_base = _normalize_api_base(config.base_url)
        self._transport = transport

    @property
    def backend_name(self) -> str:
        """Return the stable backend identifier."""
        return "openai_compatible"

    @property
    def backend_version(self) -> str:
        """Return the backend implementation version."""
        return "1.0.0"

    @property
    def config(self) -> OpenAICompatibleConfig:
        """Return the backend configuration."""
        return self._config

    def capabilities(self) -> BackendCapabilities:
        """Return capabilities exposed by the configured OpenAI-compatible server."""
        profile = get_provider_profile(self._config.provider)
        return BackendCapabilities(
            streaming=True,
            model_discovery=True,
            cancellation=True,
            native_structured_output=self._config.native_structured_output,
            inference_seed=True,
            reasoning_field=True,
            provider_name=profile.provider_id,
            reasoning_toggle=profile.supports_reasoning_toggle,
            reasoning_budget=profile.supports_reasoning_budget,
            reasoning_effort=profile.supports_reasoning_effort,
            supported_reasoning_efforts=profile.supported_reasoning_efforts,
            reasoning_included_in_completion_limit=(
                profile.reasoning_included_in_completion_limit
            ),
            completion_limit_param=profile.completion_limit_param,
        )

    def _headers(self) -> dict[str, str]:
        """Build HTTP request headers without mutating stored config."""
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._config.api_key:
            headers["Authorization"] = f"Bearer {self._config.api_key}"
        return headers

    def _build_client(self, timeout_s: float) -> httpx.AsyncClient:
        """Create a configured AsyncClient for one request lifecycle."""
        return httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_s),
            headers=self._headers(),
            transport=self._transport,
        )

    async def list_models(self) -> tuple[ModelInfo, ...]:
        """Discover models available at GET /models."""
        url = f"{self._api_base}/models"
        try:
            async with self._build_client(min(self._config.timeout_s, 15.0)) as client:
                response = await client.get(url)
        except httpx.TimeoutException as exc:
            raise InferenceTimeoutError(
                f"Model discovery timed out for {url}."
            ) from exc
        except httpx.HTTPError as exc:
            raise InferenceConnectionError(
                f"Failed to connect to {url}: {exc}"
            ) from exc

        if response.status_code >= 400:
            raise InferenceResponseError(
                f"Model discovery returned HTTP {response.status_code}."
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise InferenceResponseError(
                "Model discovery returned non-JSON response."
            ) from exc

        raw_list = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(raw_list, list):
            if isinstance(payload, dict) and isinstance(payload.get("models"), list):
                raw_list = payload["models"]
            else:
                raise InferenceResponseError(
                    "Model discovery response missing 'data' list."
                )

        models: list[ModelInfo] = []
        for entry in raw_list:
            parsed = _parse_model_entry(entry)
            if parsed is not None:
                models.append(parsed)
        return tuple(models)

    async def check_availability(self) -> BackendStatus:
        """Probe the server and return availability, models, and capabilities."""
        try:
            models = await self.list_models()
            return BackendStatus(
                available=True,
                backend_name=self.backend_name,
                backend_version=self.backend_version,
                endpoint=self._api_base,
                models=models,
                capabilities=self.capabilities(),
            )
        except Exception as exc:
            return BackendStatus(
                available=False,
                backend_name=self.backend_name,
                backend_version=self.backend_version,
                endpoint=self._api_base,
                models=(),
                capabilities=self.capabilities(),
                error=str(exc),
            )

    def _build_chat_payload(
        self,
        request: InferenceRequest,
        *,
        stream: bool,
        include_stream_usage: bool = True,
    ) -> dict[str, object]:
        """Construct a provider-validated chat completions JSON body."""
        effective = build_provider_completion_params(
            self._config.provider,
            request.sampling,
        )
        payload: dict[str, object] = {
            "model": request.model_id or self._config.model_id,
            "messages": [
                {"role": msg.role, "content": msg.content} for msg in request.messages
            ],
            "temperature": request.sampling.temperature,
            "top_p": request.sampling.top_p,
            "stream": stream,
        }
        payload.update(effective.provider_request_params)
        if request.sampling.seed is not None:
            payload["seed"] = request.sampling.seed
        if request.sampling.stop:
            payload["stop"] = list(request.sampling.stop)
        if (
            self._config.native_structured_output
            and request.response_schema is not None
        ):
            schema_spec = request.response_schema
            json_schema_obj: dict[str, object] = {
                "name": schema_spec.name,
                "strict": schema_spec.strict,
                "schema": schema_spec.schema,
            }
            if schema_spec.description:
                json_schema_obj["description"] = schema_spec.description
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": json_schema_obj,
            }
        if stream and include_stream_usage:
            payload["stream_options"] = {"include_usage": True}
        return payload

    async def generate(
        self,
        request: InferenceRequest,
        cancel_event: asyncio.Event | None = None,
    ) -> InferenceResult:
        """Execute a complete non-streaming chat completion request."""
        if cancel_event is not None and cancel_event.is_set():
            raise InferenceCancelledError("Inference cancelled before request start.")

        url = f"{self._api_base}/chat/completions"
        payload = self._build_chat_payload(request, stream=False)
        timeout_s = request.timeout_s or self._config.timeout_s
        started = time.perf_counter()

        async with self._build_client(timeout_s) as client:
            post_task = asyncio.create_task(client.post(url, json=payload))
            if cancel_event is not None:
                cancel_task = asyncio.create_task(cancel_event.wait())
                done, pending = await asyncio.wait(
                    {post_task, cancel_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                if cancel_task in done:
                    raise InferenceCancelledError("Inference cancelled during request.")
            try:
                response = await post_task
            except httpx.TimeoutException as exc:
                raise InferenceTimeoutError(
                    f"Inference request {request.request_id} timed out."
                ) from exc
            except httpx.HTTPError as exc:
                raise InferenceConnectionError(
                    f"Inference connection failed: {exc}"
                ) from exc

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        if response.status_code >= 400:
            if _is_context_overflow(response.status_code, response.text):
                raise InferenceContextOverflowError(
                    "Inference server rejected request due to context length overflow "
                    f"(HTTP {response.status_code}): {response.text[:300]}"
                )
            has_rf = "response_format" in payload
            if _is_schema_rejection(
                response.status_code,
                response.text,
                has_response_format=has_rf,
            ):
                raise InferenceSchemaError(
                    "Inference server rejected response schema "
                    f"(HTTP {response.status_code}): {response.text[:300]}"
                )
            raise InferenceResponseError(
                f"Inference server returned HTTP {response.status_code}: "
                f"{response.text[:300]}"
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise InferenceResponseError(
                "Inference server returned non-JSON response."
            ) from exc

        if not isinstance(body, dict):
            raise InferenceResponseError("Inference response must be a JSON object.")
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            raise InferenceResponseError("Inference response missing 'choices'.")
        first = choices[0]
        if not isinstance(first, dict) or not isinstance(first.get("message"), dict):
            raise InferenceResponseError("Inference choice missing 'message' object.")
        message = first["message"]
        content = message.get("content")
        raw_text = content if isinstance(content, str) else ""
        reasoning_raw = message.get("reasoning_content") or message.get("reasoning")
        reasoning_text = reasoning_raw if isinstance(reasoning_raw, str) else None
        finish_reason_raw = first.get("finish_reason")
        finish_reason = (
            finish_reason_raw if isinstance(finish_reason_raw, str) else None
        )
        usage = _extract_usage(body)
        prompt_truncated = _extract_prompt_truncated(body, finish_reason)

        tokens_per_s: float | None = None
        if usage.output_tokens is not None and elapsed_ms > 0.0:
            tokens_per_s = usage.output_tokens / (elapsed_ms / 1000.0)

        return InferenceResult(
            request_id=request.request_id,
            model_id=request.model_id or self._config.model_id,
            raw_text=raw_text,
            reasoning_text=reasoning_text,
            finish_reason=finish_reason,
            usage=usage,
            metrics=InferenceMetrics(
                time_to_first_token_ms=None,
                total_latency_ms=elapsed_ms,
                tokens_per_second=tokens_per_s,
                measurement_source="client_measured",
            ),
            cancelled=False,
            prompt_truncated=prompt_truncated,
        )

    async def generate_stream(
        self,
        request: InferenceRequest,
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[tuple[StreamChunk, InferenceResult | None]]:
        """Stream SSE chunks and yield the assembled InferenceResult at the end."""
        if cancel_event is not None and cancel_event.is_set():
            raise InferenceCancelledError("Inference cancelled before stream start.")

        url = f"{self._api_base}/chat/completions"
        timeout_s = request.timeout_s or self._config.timeout_s
        started = time.perf_counter()
        first_token_ms: float | None = None
        text_parts: list[str] = []
        reasoning_parts: list[str] = []
        finish_reason: str | None = None
        usage = TokenUsage(source="unavailable")
        prompt_truncated = False
        chunk_index = 0

        async with self._build_client(timeout_s) as client:
            include_usage = True
            for attempt in range(2):
                payload = self._build_chat_payload(
                    request,
                    stream=True,
                    include_stream_usage=include_usage,
                )
                try:
                    async with client.stream("POST", url, json=payload) as response:
                        if response.status_code >= 400:
                            error_body = (await response.aread()).decode(
                                "utf-8",
                                errors="replace",
                            )
                            if _is_context_overflow(response.status_code, error_body):
                                raise InferenceContextOverflowError(
                                    "Inference server rejected request due to context "
                                    f"length overflow (HTTP {response.status_code}): "
                                    f"{error_body[:300]}"
                                )
                            has_rf = "response_format" in payload
                            if _is_schema_rejection(
                                response.status_code,
                                error_body,
                                has_response_format=has_rf,
                                after_stream_retry=(attempt > 0),
                            ):
                                raise InferenceSchemaError(
                                    "Inference server rejected response schema "
                                    f"(HTTP {response.status_code}): {error_body[:300]}"
                                )
                            if response.status_code in (400, 422) and attempt == 0:
                                include_usage = False
                                continue
                            raise InferenceResponseError(
                                f"Streaming failed with HTTP {response.status_code}: "
                                f"{error_body[:300]}"
                            )

                        line_iter = response.aiter_lines()
                        while True:
                            if cancel_event is not None and cancel_event.is_set():
                                raise InferenceCancelledError(
                                    "Inference cancelled during streaming."
                                )
                            next_line_task = asyncio.create_task(anext(line_iter))
                            try:
                                if cancel_event is not None:
                                    cancel_task = asyncio.create_task(
                                        cancel_event.wait()
                                    )
                                    done, pending = await asyncio.wait(
                                        {next_line_task, cancel_task},
                                        return_when=asyncio.FIRST_COMPLETED,
                                    )
                                    for task in pending:
                                        task.cancel()
                                    if cancel_task in done:
                                        raise InferenceCancelledError(
                                            "Inference cancelled during streaming."
                                        )
                                raw_line = await next_line_task
                            except StopAsyncIteration:
                                break

                            line = raw_line.strip()
                            if not line or not line.startswith("data:"):
                                continue
                            data_str = line[5:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                event_obj = json.loads(data_str)
                            except ValueError as exc:
                                raise InferenceResponseError(
                                    "Malformed JSON in SSE stream chunk."
                                ) from exc
                            if not isinstance(event_obj, dict):
                                continue

                            chunk_usage = _extract_usage(event_obj)
                            if chunk_usage.source != "unavailable":
                                usage = chunk_usage
                            if _extract_prompt_truncated(event_obj, finish_reason):
                                prompt_truncated = True

                            choices = event_obj.get("choices")
                            if not isinstance(choices, list) or not choices:
                                continue
                            choice = choices[0]
                            if not isinstance(choice, dict):
                                continue
                            fr = choice.get("finish_reason")
                            if isinstance(fr, str):
                                finish_reason = fr
                                if _extract_prompt_truncated(event_obj, finish_reason):
                                    prompt_truncated = True
                            delta = choice.get("delta")
                            if not isinstance(delta, dict):
                                continue
                            delta_text = delta.get("content")
                            delta_reasoning = delta.get("reasoning_content") or (
                                delta.get("reasoning")
                            )
                            text_piece = (
                                delta_text if isinstance(delta_text, str) else ""
                            )
                            reasoning_piece = (
                                delta_reasoning
                                if isinstance(delta_reasoning, str)
                                else ""
                            )
                            if text_piece or reasoning_piece:
                                if first_token_ms is None:
                                    first_token_ms = (
                                        time.perf_counter() - started
                                    ) * 1000.0
                                if text_piece:
                                    text_parts.append(text_piece)
                                if reasoning_piece:
                                    reasoning_parts.append(reasoning_piece)
                                chunk = StreamChunk(
                                    request_id=request.request_id,
                                    delta_text=text_piece,
                                    delta_reasoning=reasoning_piece,
                                    chunk_index=chunk_index,
                                    finished=False,
                                )
                                chunk_index += 1
                                yield chunk, None
                        break
                except httpx.TimeoutException as exc:
                    raise InferenceTimeoutError(
                        f"Streaming request {request.request_id} timed out."
                    ) from exc
                except httpx.HTTPError as exc:
                    raise InferenceConnectionError(
                        f"Streaming connection failed: {exc}"
                    ) from exc

        total_ms = (time.perf_counter() - started) * 1000.0
        tokens_per_s: float | None = None
        if usage.output_tokens is not None and total_ms > 0.0:
            tokens_per_s = usage.output_tokens / (total_ms / 1000.0)

        final_result = InferenceResult(
            request_id=request.request_id,
            model_id=request.model_id or self._config.model_id,
            raw_text="".join(text_parts),
            reasoning_text="".join(reasoning_parts) if reasoning_parts else None,
            finish_reason=finish_reason,
            usage=usage,
            metrics=InferenceMetrics(
                time_to_first_token_ms=first_token_ms,
                total_latency_ms=total_ms,
                tokens_per_second=tokens_per_s,
                measurement_source="client_measured",
            ),
            cancelled=False,
            prompt_truncated=prompt_truncated,
        )
        yield (
            StreamChunk(
                request_id=request.request_id,
                delta_text="",
                delta_reasoning="",
                chunk_index=chunk_index,
                finished=True,
            ),
            final_result,
        )
