"""Backend-independent inference data types and exceptions."""

from dataclasses import dataclass, field
from typing import Literal

type InferenceRole = Literal["system", "user", "assistant"]
type UsageSource = Literal["backend_reported", "client_estimated", "unavailable"]
type MeasurementSource = Literal["backend_reported", "client_measured", "unavailable"]
type StructuredOutputMode = Literal["prompt_json", "native_json_schema"]
type OpenAIProvider = Literal["generic", "dashscope", "openrouter"]
type ReasoningEffort = Literal[
    "none", "minimal", "low", "medium", "high", "xhigh", "max"
]
type ExhaustionKind = Literal[
    "none",
    "reasoning_budget_exhausted",
    "response_truncated",
    "context_overflow",
    "experiment_budget_exhausted",
]


class InferenceError(Exception):
    """Base error for model inference failures."""


class InferenceConfigError(InferenceError, ValueError):
    """Error raised for incompatible provider or reasoning parameters."""


class InferenceConnectionError(InferenceError):
    """Error raised when the inference server cannot be reached."""


class InferenceTimeoutError(InferenceError):
    """Error raised when an inference request exceeds its timeout."""


class InferenceCancelledError(InferenceError):
    """Error raised when an in-flight inference request is cancelled."""


class InferenceResponseError(InferenceError):
    """Error raised when an inference server returns an invalid payload."""


class InferenceSchemaError(InferenceResponseError):
    """Error raised when an inference server rejects a supplied response schema."""


class InferenceContextOverflowError(InferenceResponseError):
    """Error raised when the server rejects a request for context length overflow."""


@dataclass(frozen=True, slots=True)
class InferenceMessage:
    """Single role-tagged message supplied to an inference backend."""

    role: InferenceRole
    content: str


@dataclass(frozen=True, slots=True)
class SamplingConfig:
    """Sampling and optional reasoning parameters for model generation."""

    temperature: float = 0.2
    top_p: float = 0.95
    max_tokens: int = 1024
    seed: int | None = None
    stop: tuple[str, ...] = ()
    reasoning_enabled: bool | None = None
    reasoning_budget_tokens: int | None = None
    reasoning_effort: ReasoningEffort | None = None
    max_completion_tokens: int | None = None

    def __post_init__(self) -> None:
        """Validate parameter ranges and mutual exclusivity."""
        if self.max_tokens < 1:
            raise InferenceConfigError("max_tokens must be at least 1.")
        if self.max_completion_tokens is not None and self.max_completion_tokens < 1:
            raise InferenceConfigError("max_completion_tokens must be at least 1.")
        if (
            self.reasoning_budget_tokens is not None
            and self.reasoning_budget_tokens < 1
        ):
            raise InferenceConfigError("reasoning_budget_tokens must be at least 1.")
        if (
            self.reasoning_budget_tokens is not None
            and self.reasoning_effort is not None
        ):
            raise InferenceConfigError(
                "reasoning_budget_tokens and reasoning_effort are mutually exclusive."
            )
        if self.reasoning_enabled is False and (
            self.reasoning_budget_tokens is not None
            or self.reasoning_effort is not None
        ):
            raise InferenceConfigError(
                "Cannot set reasoning_budget_tokens or reasoning_effort "
                "when reasoning_enabled is False."
            )
        if self.reasoning_enabled is True and self.reasoning_effort == "none":
            raise InferenceConfigError(
                "Cannot set reasoning_enabled=True with reasoning_effort='none'."
            )

    def effective_completion_limit(self) -> int:
        """Return total completion token limit including reasoning tokens."""
        if self.max_completion_tokens is not None:
            return self.max_completion_tokens
        return self.max_tokens

    def has_reasoning_controls(self) -> bool:
        """Return True when any reasoning parameter is explicitly configured."""
        return any(
            val is not None
            for val in (
                self.reasoning_enabled,
                self.reasoning_budget_tokens,
                self.reasoning_effort,
            )
        )

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable representation of sampling settings."""
        return {
            "temperature": self.temperature,
            "top_p": self.top_p,
            "max_tokens": self.max_tokens,
            "max_completion_tokens": self.max_completion_tokens,
            "seed": self.seed,
            "stop": list(self.stop),
            "reasoning_enabled": self.reasoning_enabled,
            "reasoning_budget_tokens": self.reasoning_budget_tokens,
            "reasoning_effort": self.reasoning_effort,
        }


@dataclass(frozen=True, slots=True)
class BackendCapabilities:
    """Capabilities supported by an inference backend."""

    streaming: bool
    model_discovery: bool
    cancellation: bool
    native_structured_output: bool
    inference_seed: bool
    reasoning_field: bool
    hidden_states: bool = False
    residual_stream: bool = False
    attention_weights: bool = False
    kv_cache: bool = False
    activation_hooks: bool = False
    graph_integration: bool = False
    provider_name: str = "generic"
    reasoning_toggle: bool = False
    reasoning_budget: bool = False
    reasoning_effort: bool = False
    supported_reasoning_efforts: tuple[str, ...] = ()
    reasoning_included_in_completion_limit: bool = False
    completion_limit_param: Literal["max_tokens", "max_completion_tokens"] = (
        "max_tokens"
    )


@dataclass(frozen=True, slots=True)
class ModelInfo:
    """Metadata describing one model exposed by a backend."""

    model_id: str
    owned_by: str | None = None
    context_length: int | None = None
    quantization: str | None = None
    precision: str | None = None
    revision: str | None = None


@dataclass(frozen=True, slots=True)
class BackendStatus:
    """Availability, discovered models, and capabilities of a backend."""

    available: bool
    backend_name: str
    backend_version: str
    endpoint: str | None
    models: tuple[ModelInfo, ...]
    capabilities: BackendCapabilities
    error: str | None = None


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Token counts with explicit provenance without double-counting reasoning."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cached_input_tokens: int | None = None
    reasoning_tokens: int | None = None
    answer_tokens: int | None = None
    source: UsageSource = "unavailable"

    @property
    def total_completion_tokens(self) -> int | None:
        """Return total completion tokens inclusive of reasoning tokens."""
        return self.output_tokens


@dataclass(frozen=True, slots=True)
class InferenceMetrics:
    """Latency and throughput measurements for an inference request."""

    time_to_first_token_ms: float | None = None
    total_latency_ms: float | None = None
    tokens_per_second: float | None = None
    measurement_source: MeasurementSource = "client_measured"


@dataclass(frozen=True, slots=True)
class JsonSchemaResponseFormat:
    """Provider-independent JSON Schema constraint for structured model output."""

    name: str
    schema: dict[str, object]
    strict: bool = True
    description: str | None = None


@dataclass(frozen=True, slots=True)
class InferenceRequest:
    """Complete immutable request passed to an inference backend."""

    request_id: str
    model_id: str
    messages: tuple[InferenceMessage, ...]
    sampling: SamplingConfig = field(default_factory=SamplingConfig)
    context_limit_tokens: int | None = None
    timeout_s: float = 60.0
    response_schema: JsonSchemaResponseFormat | None = None


@dataclass(frozen=True, slots=True)
class StreamChunk:
    """Incremental streamed output chunk from an inference backend."""

    request_id: str
    delta_text: str = ""
    delta_reasoning: str = ""
    chunk_index: int = 0
    finished: bool = False


@dataclass(frozen=True, slots=True)
class InferenceResult:
    """Completed inference response with raw text, usage, and metrics."""

    request_id: str
    model_id: str
    raw_text: str
    reasoning_text: str | None = None
    finish_reason: str | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)
    metrics: InferenceMetrics = field(default_factory=InferenceMetrics)
    cancelled: bool = False
    prompt_truncated: bool = False
