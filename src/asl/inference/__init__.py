"""Backend-independent inference interface and implementations."""

from asl.inference.openai_compat import (
    OpenAICompatibleBackend,
    OpenAICompatibleConfig,
)
from asl.inference.protocol import InferenceBackend
from asl.inference.scripted import ScriptedInferenceBackend, ScriptedReply
from asl.inference.types import (
    BackendCapabilities,
    BackendStatus,
    InferenceCancelledError,
    InferenceConnectionError,
    InferenceError,
    InferenceMessage,
    InferenceMetrics,
    InferenceRequest,
    InferenceResponseError,
    InferenceResult,
    InferenceRole,
    InferenceTimeoutError,
    MeasurementSource,
    ModelInfo,
    SamplingConfig,
    StreamChunk,
    TokenUsage,
    UsageSource,
)

__all__: list[str] = [
    "BackendCapabilities",
    "BackendStatus",
    "InferenceBackend",
    "InferenceCancelledError",
    "InferenceConnectionError",
    "InferenceError",
    "InferenceMessage",
    "InferenceMetrics",
    "InferenceRequest",
    "InferenceResponseError",
    "InferenceResult",
    "InferenceRole",
    "InferenceTimeoutError",
    "MeasurementSource",
    "ModelInfo",
    "OpenAICompatibleBackend",
    "OpenAICompatibleConfig",
    "SamplingConfig",
    "ScriptedInferenceBackend",
    "ScriptedReply",
    "StreamChunk",
    "TokenUsage",
    "UsageSource",
]
