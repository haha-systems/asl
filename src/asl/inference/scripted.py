"""Deterministic scripted inference backend for offline automated testing."""

import asyncio
import time
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass

from asl.inference.providers import resolve_effective_reasoning_for_capabilities
from asl.inference.types import (
    BackendCapabilities,
    BackendStatus,
    InferenceCancelledError,
    InferenceError,
    InferenceMetrics,
    InferenceRequest,
    InferenceResult,
    ModelInfo,
    StreamChunk,
    TokenUsage,
)


@dataclass(frozen=True, slots=True)
class ScriptedReply:
    """Predefined reply, stream segments, delays, or simulated error."""

    text: str = ""
    reasoning: str | None = None
    chunks: tuple[str, ...] | None = None
    chunk_delay_s: float = 0.0
    initial_delay_s: float = 0.0
    error: InferenceError | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_input_tokens: int | None = None
    reasoning_tokens: int | None = None
    answer_tokens: int | None = None
    finish_reason: str | None = "stop"
    prompt_truncated: bool = False


async def _sleep_or_cancel(
    delay_s: float,
    cancel_event: asyncio.Event | None,
) -> None:
    """Sleep for delay_s unless cancel_event triggers first."""
    if delay_s <= 0.0:
        if cancel_event is not None and cancel_event.is_set():
            raise InferenceCancelledError("Scripted inference cancelled.")
        return
    if cancel_event is None:
        await asyncio.sleep(delay_s)
        return
    if cancel_event.is_set():
        raise InferenceCancelledError("Scripted inference cancelled.")
    sleep_task = asyncio.create_task(asyncio.sleep(delay_s))
    cancel_task = asyncio.create_task(cancel_event.wait())
    done, pending = await asyncio.wait(
        {sleep_task, cancel_task},
        return_when=asyncio.FIRST_COMPLETED,
    )
    for task in pending:
        task.cancel()
    if cancel_task in done:
        raise InferenceCancelledError("Scripted inference cancelled.")


class ScriptedInferenceBackend:
    """Deterministic test inference backend without a live model server."""

    def __init__(
        self,
        replies: Sequence[ScriptedReply] | Callable[[InferenceRequest], ScriptedReply],
        *,
        model_id: str = "scripted-test-model",
        available: bool = True,
        unavailable_reason: str | None = None,
        native_structured_output: bool = False,
        supports_reasoning_controls: bool = True,
    ) -> None:
        """Initialize from a sequence of ScriptedReply items or a callback."""
        self._replies = replies
        self._model_id = model_id
        self._available = available
        self._unavailable_reason = unavailable_reason
        self._native_structured_output = native_structured_output
        self._supports_reasoning_controls = supports_reasoning_controls
        self._call_index = 0
        self.recorded_requests: list[InferenceRequest] = []

    @property
    def backend_name(self) -> str:
        """Return the stable backend identifier."""
        return "scripted"

    @property
    def backend_version(self) -> str:
        """Return the backend implementation version."""
        return "1.0.0"

    def capabilities(self) -> BackendCapabilities:
        """Return capabilities supported by the scripted backend."""
        efforts = (
            ("none", "minimal", "low", "medium", "high", "xhigh", "max")
            if self._supports_reasoning_controls
            else ()
        )
        return BackendCapabilities(
            streaming=True,
            model_discovery=True,
            cancellation=True,
            native_structured_output=self._native_structured_output,
            inference_seed=True,
            reasoning_field=True,
            provider_name="scripted",
            reasoning_toggle=self._supports_reasoning_controls,
            reasoning_budget=self._supports_reasoning_controls,
            reasoning_effort=self._supports_reasoning_controls,
            supported_reasoning_efforts=efforts,
            reasoning_included_in_completion_limit=True,
            completion_limit_param="max_tokens",
        )

    async def list_models(self) -> tuple[ModelInfo, ...]:
        """Return the configured scripted model entry."""
        if not self._available:
            return ()
        return (
            ModelInfo(
                model_id=self._model_id,
                owned_by="asl-test",
                context_length=32768,
            ),
        )

    async def check_availability(self) -> BackendStatus:
        """Return availability status without requiring network I/O."""
        return BackendStatus(
            available=self._available,
            backend_name=self.backend_name,
            backend_version=self.backend_version,
            endpoint="scripted://local",
            models=await self.list_models(),
            capabilities=self.capabilities(),
            error=self._unavailable_reason if not self._available else None,
        )

    def _next_reply(self, request: InferenceRequest) -> ScriptedReply:
        """Validate sampling against capabilities and select next ScriptedReply."""
        resolve_effective_reasoning_for_capabilities(
            self.capabilities(),
            request.sampling,
        )
        self.recorded_requests.append(request)
        if callable(self._replies):
            return self._replies(request)
        if self._call_index >= len(self._replies):
            raise InferenceError(
                f"ScriptedInferenceBackend exhausted after {len(self._replies)} calls."
            )
        reply = self._replies[self._call_index]
        self._call_index += 1
        return reply

    async def generate(
        self,
        request: InferenceRequest,
        cancel_event: asyncio.Event | None = None,
    ) -> InferenceResult:
        """Return a complete scripted inference result."""
        started = time.perf_counter()
        reply = self._next_reply(request)
        await _sleep_or_cancel(reply.initial_delay_s, cancel_event)
        if reply.error is not None:
            raise reply.error

        raw_text = "".join(reply.chunks) if reply.chunks is not None else reply.text
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        usage = self._build_usage(reply)
        tokens_per_s = (
            usage.output_tokens / (elapsed_ms / 1000.0)
            if usage.output_tokens is not None and elapsed_ms > 0.0
            else None
        )
        return InferenceResult(
            request_id=request.request_id,
            model_id=request.model_id or self._model_id,
            raw_text=raw_text,
            reasoning_text=reply.reasoning,
            finish_reason=reply.finish_reason,
            usage=usage,
            metrics=InferenceMetrics(
                time_to_first_token_ms=None,
                total_latency_ms=elapsed_ms,
                tokens_per_second=tokens_per_s,
                measurement_source="client_measured",
            ),
            cancelled=False,
            prompt_truncated=reply.prompt_truncated,
        )

    async def generate_stream(
        self,
        request: InferenceRequest,
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[tuple[StreamChunk, InferenceResult | None]]:
        """Stream scripted chunks and yield the final InferenceResult."""
        started = time.perf_counter()
        reply = self._next_reply(request)
        await _sleep_or_cancel(reply.initial_delay_s, cancel_event)
        if reply.error is not None:
            raise reply.error

        chunks = (
            reply.chunks
            if reply.chunks is not None
            else ([reply.text] if reply.text else [])
        )
        first_token_ms: float | None = None
        chunk_index = 0
        if reply.reasoning:
            first_token_ms = (time.perf_counter() - started) * 1000.0
            yield (
                StreamChunk(
                    request_id=request.request_id,
                    delta_reasoning=reply.reasoning,
                    chunk_index=chunk_index,
                    finished=False,
                ),
                None,
            )
            chunk_index += 1

        for piece in chunks:
            await _sleep_or_cancel(reply.chunk_delay_s, cancel_event)
            if first_token_ms is None:
                first_token_ms = (time.perf_counter() - started) * 1000.0
            yield (
                StreamChunk(
                    request_id=request.request_id,
                    delta_text=piece,
                    chunk_index=chunk_index,
                    finished=False,
                ),
                None,
            )
            chunk_index += 1

        total_ms = (time.perf_counter() - started) * 1000.0
        raw_text = "".join(chunks)
        usage = self._build_usage(reply)
        tokens_per_s = (
            usage.output_tokens / (total_ms / 1000.0)
            if usage.output_tokens is not None and total_ms > 0.0
            else None
        )
        result = InferenceResult(
            request_id=request.request_id,
            model_id=request.model_id or self._model_id,
            raw_text=raw_text,
            reasoning_text=reply.reasoning,
            finish_reason=reply.finish_reason,
            usage=usage,
            metrics=InferenceMetrics(
                time_to_first_token_ms=first_token_ms,
                total_latency_ms=total_ms,
                tokens_per_second=tokens_per_s,
                measurement_source="client_measured",
            ),
            cancelled=False,
            prompt_truncated=reply.prompt_truncated,
        )
        yield (
            StreamChunk(
                request_id=request.request_id,
                chunk_index=chunk_index,
                finished=True,
            ),
            result,
        )

    @staticmethod
    def _build_usage(reply: ScriptedReply) -> TokenUsage:
        """Build TokenUsage from explicit scripted token counts without double-count."""
        if (
            reply.input_tokens is None
            and reply.output_tokens is None
            and reply.reasoning_tokens is None
            and reply.answer_tokens is None
        ):
            return TokenUsage(source="unavailable")
        if reply.output_tokens is not None and reply.reasoning_tokens is not None:
            out_tok: int | None = reply.output_tokens
            ans_tok: int | None = (
                reply.answer_tokens
                if reply.answer_tokens is not None
                else max(0, reply.output_tokens - reply.reasoning_tokens)
            )
        elif reply.output_tokens is None and (
            reply.reasoning_tokens is not None or reply.answer_tokens is not None
        ):
            out_tok = (reply.reasoning_tokens or 0) + (reply.answer_tokens or 0)
            ans_tok = reply.answer_tokens
        else:
            out_tok = reply.output_tokens
            ans_tok = reply.answer_tokens

        total = (reply.input_tokens or 0) + (out_tok or 0)
        return TokenUsage(
            input_tokens=reply.input_tokens,
            output_tokens=out_tok,
            total_tokens=total,
            cached_input_tokens=reply.cached_input_tokens,
            reasoning_tokens=reply.reasoning_tokens,
            answer_tokens=ans_tok,
            source="backend_reported",
        )
