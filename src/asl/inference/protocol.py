"""Protocol defining the backend-independent inference interface."""

import asyncio
from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from asl.inference.types import (
    BackendCapabilities,
    BackendStatus,
    InferenceRequest,
    InferenceResult,
    ModelInfo,
    StreamChunk,
)


@runtime_checkable
class InferenceBackend(Protocol):
    """Protocol implemented by all ASL inference backends."""

    @property
    def backend_name(self) -> str:
        """Return the stable backend identifier."""
        ...

    @property
    def backend_version(self) -> str:
        """Return the backend implementation version."""
        ...

    def capabilities(self) -> BackendCapabilities:
        """Return capabilities supported by this backend."""
        ...

    async def check_availability(self) -> BackendStatus:
        """Check whether the backend is reachable and discover its models."""
        ...

    async def list_models(self) -> tuple[ModelInfo, ...]:
        """Return models currently available on the backend."""
        ...

    async def generate(
        self,
        request: InferenceRequest,
        cancel_event: asyncio.Event | None = None,
    ) -> InferenceResult:
        """Execute a complete non-streaming inference request."""
        ...

    def generate_stream(
        self,
        request: InferenceRequest,
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[tuple[StreamChunk, InferenceResult | None]]:
        """Stream chunks and yield a final InferenceResult on the last item."""
        ...
