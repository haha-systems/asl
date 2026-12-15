"""Provider capability profiles and reasoning parameter mapping."""

from dataclasses import dataclass
from typing import Literal, cast

from asl.inference.types import (
    BackendCapabilities,
    InferenceConfigError,
    OpenAIProvider,
    ReasoningEffort,
    SamplingConfig,
)

MIN_STRUCTURED_ANSWER_HEADROOM_TOKENS: int = 128


@dataclass(frozen=True, slots=True)
class ProviderProfile:
    """Capability and wire-parameter profile for an OpenAI-compatible provider."""

    provider_id: OpenAIProvider
    display_name: str
    default_base_url: str
    supports_reasoning_toggle: bool
    supports_reasoning_budget: bool
    supports_reasoning_effort: bool
    supported_reasoning_efforts: tuple[ReasoningEffort, ...]
    completion_limit_param: Literal["max_tokens", "max_completion_tokens"]
    reasoning_included_in_completion_limit: bool

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-serializable capability dictionary."""
        return {
            "provider_id": self.provider_id,
            "display_name": self.display_name,
            "default_base_url": self.default_base_url,
            "supports_reasoning_toggle": self.supports_reasoning_toggle,
            "supports_reasoning_budget": self.supports_reasoning_budget,
            "supports_reasoning_effort": self.supports_reasoning_effort,
            "supported_reasoning_efforts": list(self.supported_reasoning_efforts),
            "completion_limit_param": self.completion_limit_param,
            "reasoning_included_in_completion_limit": (
                self.reasoning_included_in_completion_limit
            ),
        }


PROVIDER_PROFILES: dict[OpenAIProvider, ProviderProfile] = {
    "generic": ProviderProfile(
        provider_id="generic",
        display_name="Generic OpenAI-Compatible",
        default_base_url="http://127.0.0.1:8080/v1",
        supports_reasoning_toggle=False,
        supports_reasoning_budget=False,
        supports_reasoning_effort=False,
        supported_reasoning_efforts=(),
        completion_limit_param="max_tokens",
        reasoning_included_in_completion_limit=False,
    ),
    "dashscope": ProviderProfile(
        provider_id="dashscope",
        display_name="Alibaba / DashScope",
        default_base_url="https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        supports_reasoning_toggle=True,
        supports_reasoning_budget=True,
        supports_reasoning_effort=True,
        supported_reasoning_efforts=("low", "medium", "high", "xhigh"),
        completion_limit_param="max_completion_tokens",
        reasoning_included_in_completion_limit=True,
    ),
    "openrouter": ProviderProfile(
        provider_id="openrouter",
        display_name="OpenRouter",
        default_base_url="https://openrouter.ai/api/v1",
        supports_reasoning_toggle=True,
        supports_reasoning_budget=True,
        supports_reasoning_effort=True,
        supported_reasoning_efforts=(
            "none",
            "minimal",
            "low",
            "medium",
            "high",
            "xhigh",
            "max",
        ),
        completion_limit_param="max_tokens",
        reasoning_included_in_completion_limit=True,
    ),
}


def get_provider_profile(provider: str) -> ProviderProfile:
    """Return the verified ProviderProfile for provider, or raise on unknown ID."""
    profile = PROVIDER_PROFILES.get(provider)  # type: ignore[arg-type]
    if profile is None:
        supported = ", ".join(PROVIDER_PROFILES.keys())
        raise InferenceConfigError(
            f"Unknown OpenAI-compatible provider {provider!r}. "
            f"Supported providers: {supported}."
        )
    return profile


def list_provider_profiles() -> tuple[ProviderProfile, ...]:
    """Return all registered provider capability profiles in stable order."""
    return tuple(PROVIDER_PROFILES.values())


@dataclass(frozen=True, slots=True)
class EffectiveReasoningConfig:
    """Resolved reasoning settings and wire parameters for provenance logging."""

    provider: str
    configured_reasoning_enabled: bool | None
    configured_reasoning_budget_tokens: int | None
    configured_reasoning_effort: str | None
    configured_max_completion_tokens: int | None
    effective_reasoning_enabled: bool | None
    effective_reasoning_budget_tokens: int | None
    effective_reasoning_effort: str | None
    effective_completion_limit_tokens: int
    completion_limit_param: str
    reasoning_included_in_completion_limit: bool
    reserved_answer_headroom_tokens: int | None
    provider_request_params: dict[str, object]

    def to_dict(self) -> dict[str, object]:
        """Return JSON-serializable effective configuration without secrets."""
        return {
            "provider": self.provider,
            "configured_reasoning_enabled": self.configured_reasoning_enabled,
            "configured_reasoning_budget_tokens": (
                self.configured_reasoning_budget_tokens
            ),
            "configured_reasoning_effort": self.configured_reasoning_effort,
            "configured_max_completion_tokens": (self.configured_max_completion_tokens),
            "effective_reasoning_enabled": self.effective_reasoning_enabled,
            "effective_reasoning_budget_tokens": self.effective_reasoning_budget_tokens,
            "effective_reasoning_effort": self.effective_reasoning_effort,
            "effective_completion_limit_tokens": (
                self.effective_completion_limit_tokens
            ),
            "completion_limit_param": self.completion_limit_param,
            "reasoning_included_in_completion_limit": (
                self.reasoning_included_in_completion_limit
            ),
            "reserved_answer_headroom_tokens": self.reserved_answer_headroom_tokens,
            "provider_request_params": dict(self.provider_request_params),
        }


def _validate_reasoning_against_limits(
    *,
    label: str,
    supports_toggle: bool,
    supports_budget: bool,
    supports_effort: bool,
    supported_efforts: tuple[str, ...],
    reasoning_included_in_completion_limit: bool,
    sampling: SamplingConfig,
    min_answer_headroom: int,
) -> tuple[bool | None, int | None]:
    """Validate SamplingConfig against capability flags and compute headroom."""
    if sampling.reasoning_enabled is not None and not supports_toggle:
        raise InferenceConfigError(
            f"Provider {label!r} does not support reasoning_enabled."
        )
    if sampling.reasoning_budget_tokens is not None and not supports_budget:
        raise InferenceConfigError(
            f"Provider {label!r} does not support reasoning_budget_tokens."
        )
    if sampling.reasoning_effort is not None:
        if not supports_effort:
            raise InferenceConfigError(
                f"Provider {label!r} does not support reasoning_effort."
            )
        if sampling.reasoning_effort not in supported_efforts:
            allowed = ", ".join(supported_efforts)
            raise InferenceConfigError(
                f"Provider {label!r} does not support reasoning_effort="
                f"{sampling.reasoning_effort!r}. Supported values: {allowed}."
            )

    completion_limit = sampling.effective_completion_limit()
    headroom: int | None = None
    if (
        sampling.reasoning_budget_tokens is not None
        and reasoning_included_in_completion_limit
    ):
        headroom = completion_limit - sampling.reasoning_budget_tokens
        if headroom <= 0:
            raise InferenceConfigError(
                f"Completion limit ({completion_limit}) must exceed "
                f"reasoning_budget_tokens ({sampling.reasoning_budget_tokens}) "
                f"because provider {label!r} counts reasoning within completion tokens."
            )
        if headroom < min_answer_headroom:
            raise InferenceConfigError(
                f"Completion limit ({completion_limit}) leaves only {headroom} tokens "
                f"for the structured participant response after "
                f"reasoning_budget_tokens ({sampling.reasoning_budget_tokens}); "
                f"at least {min_answer_headroom} answer tokens are required."
            )

    if (
        sampling.reasoning_enabled is True
        or sampling.reasoning_budget_tokens is not None
    ):
        effective_enabled: bool | None = True
    elif sampling.reasoning_effort is not None and sampling.reasoning_effort != "none":
        effective_enabled = True
    elif sampling.reasoning_enabled is False or sampling.reasoning_effort == "none":
        effective_enabled = False
    else:
        effective_enabled = None

    return effective_enabled, headroom


def _build_dashscope_params(
    sampling: SamplingConfig,
    completion_limit: int,
) -> dict[str, object]:
    """Build Alibaba / DashScope OpenAI-compatible completion and thinking params."""
    params: dict[str, object] = {}
    if sampling.has_reasoning_controls() or sampling.max_completion_tokens is not None:
        params["max_completion_tokens"] = completion_limit
    else:
        params["max_tokens"] = completion_limit

    if sampling.reasoning_enabled is not None:
        params["enable_thinking"] = sampling.reasoning_enabled
    if sampling.reasoning_budget_tokens is not None:
        params["thinking_budget"] = sampling.reasoning_budget_tokens
        if sampling.reasoning_enabled is None:
            params["enable_thinking"] = True
    if sampling.reasoning_effort is not None:
        params["reasoning_effort"] = sampling.reasoning_effort
        if sampling.reasoning_enabled is None:
            params["enable_thinking"] = True
    return params


def _build_openrouter_params(
    sampling: SamplingConfig,
    completion_limit: int,
) -> dict[str, object]:
    """Build OpenRouter chat completions parameters with unified reasoning object."""
    params: dict[str, object] = {"max_tokens": completion_limit}
    reasoning_obj: dict[str, object] = {}
    if sampling.reasoning_enabled is not None:
        reasoning_obj["enabled"] = sampling.reasoning_enabled
    if sampling.reasoning_budget_tokens is not None:
        reasoning_obj["max_tokens"] = sampling.reasoning_budget_tokens
    if sampling.reasoning_effort is not None:
        reasoning_obj["effort"] = sampling.reasoning_effort
    if reasoning_obj:
        params["reasoning"] = reasoning_obj
    return params


def build_provider_completion_params(
    provider: OpenAIProvider,
    sampling: SamplingConfig,
    *,
    min_answer_headroom: int = MIN_STRUCTURED_ANSWER_HEADROOM_TOKENS,
) -> EffectiveReasoningConfig:
    """Validate and map SamplingConfig into provider-specific HTTP fields."""
    profile = get_provider_profile(provider)
    effective_enabled, headroom = _validate_reasoning_against_limits(
        label=provider,
        supports_toggle=profile.supports_reasoning_toggle,
        supports_budget=profile.supports_reasoning_budget,
        supports_effort=profile.supports_reasoning_effort,
        supported_efforts=profile.supported_reasoning_efforts,
        reasoning_included_in_completion_limit=(
            profile.reasoning_included_in_completion_limit
        ),
        sampling=sampling,
        min_answer_headroom=min_answer_headroom,
    )
    completion_limit = sampling.effective_completion_limit()

    if provider == "generic":
        params: dict[str, object] = {"max_tokens": completion_limit}
        limit_param = "max_tokens"
    elif provider == "dashscope":
        params = _build_dashscope_params(sampling, completion_limit)
        limit_param = (
            "max_completion_tokens"
            if "max_completion_tokens" in params
            else "max_tokens"
        )
    else:
        params = _build_openrouter_params(sampling, completion_limit)
        limit_param = "max_tokens"

    return EffectiveReasoningConfig(
        provider=profile.provider_id,
        configured_reasoning_enabled=sampling.reasoning_enabled,
        configured_reasoning_budget_tokens=sampling.reasoning_budget_tokens,
        configured_reasoning_effort=sampling.reasoning_effort,
        configured_max_completion_tokens=sampling.max_completion_tokens,
        effective_reasoning_enabled=effective_enabled,
        effective_reasoning_budget_tokens=sampling.reasoning_budget_tokens,
        effective_reasoning_effort=sampling.reasoning_effort,
        effective_completion_limit_tokens=completion_limit,
        completion_limit_param=limit_param,
        reasoning_included_in_completion_limit=(
            profile.reasoning_included_in_completion_limit
        ),
        reserved_answer_headroom_tokens=headroom,
        provider_request_params=params,
    )


def resolve_effective_reasoning_for_capabilities(
    capabilities: BackendCapabilities,
    sampling: SamplingConfig,
    *,
    min_answer_headroom: int = MIN_STRUCTURED_ANSWER_HEADROOM_TOKENS,
) -> EffectiveReasoningConfig:
    """Validate SamplingConfig against arbitrary BackendCapabilities."""
    if capabilities.provider_name in PROVIDER_PROFILES:
        provider = cast(OpenAIProvider, capabilities.provider_name)
        return build_provider_completion_params(
            provider,
            sampling,
            min_answer_headroom=min_answer_headroom,
        )

    effective_enabled, headroom = _validate_reasoning_against_limits(
        label=capabilities.provider_name,
        supports_toggle=capabilities.reasoning_toggle,
        supports_budget=capabilities.reasoning_budget,
        supports_effort=capabilities.reasoning_effort,
        supported_efforts=capabilities.supported_reasoning_efforts,
        reasoning_included_in_completion_limit=(
            capabilities.reasoning_included_in_completion_limit
        ),
        sampling=sampling,
        min_answer_headroom=min_answer_headroom,
    )
    completion_limit = sampling.effective_completion_limit()
    return EffectiveReasoningConfig(
        provider=capabilities.provider_name,
        configured_reasoning_enabled=sampling.reasoning_enabled,
        configured_reasoning_budget_tokens=sampling.reasoning_budget_tokens,
        configured_reasoning_effort=sampling.reasoning_effort,
        configured_max_completion_tokens=sampling.max_completion_tokens,
        effective_reasoning_enabled=effective_enabled,
        effective_reasoning_budget_tokens=sampling.reasoning_budget_tokens,
        effective_reasoning_effort=sampling.reasoning_effort,
        effective_completion_limit_tokens=completion_limit,
        completion_limit_param=capabilities.completion_limit_param,
        reasoning_included_in_completion_limit=(
            capabilities.reasoning_included_in_completion_limit
        ),
        reserved_answer_headroom_tokens=headroom,
        provider_request_params={},
    )
