"""Explicit, observable participant conversation context management and integrity."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from asl.experiments.protocol import ContextConfig, ContextPolicy
from asl.inference import InferenceMessage

type ContextIntegrityStatus = Literal[
    "ok",
    "suspected_truncation",
    "confirmed_truncation",
]


def estimate_tokens(messages: Sequence[InferenceMessage]) -> int:
    """Estimate input token count deterministically without silent truncation."""
    return sum(max(1, (len(msg.content) + 3) // 4) + 4 for msg in messages)


class ContextTurn(BaseModel):
    """One recorded user/assistant exchange stored in participant context."""

    tick: int
    user_content: str
    assistant_content: str


@dataclass(frozen=True, slots=True)
class ContextBuildResult:
    """Exact messages built for one inference request plus diagnostic metadata."""

    messages: tuple[InferenceMessage, ...]
    dropped_turns: int
    total_chars: int
    message_count: int
    estimated_input_tokens: int
    transformations: tuple[str, ...]


class ContextIntegrityReport(BaseModel):
    """Context accounting and truncation check for one inference request."""

    tick: int
    request_id: str
    status: ContextIntegrityStatus
    can_proceed: bool = True
    available_input_tokens: int | None = None
    submitted_message_count: int
    submitted_context_chars: int
    estimated_input_tokens: int
    backend_input_tokens: int | None = None
    backend_cached_tokens: int | None = None
    configured_context_capacity_tokens: int | None = None
    reserved_output_tokens: int
    transformations: list[str] = Field(default_factory=list)
    backend_reported_truncation: bool = False
    warnings: list[str] = Field(default_factory=list)


class ContextIntegrityMonitor:
    """Monitors context accounting and detects confirmed or suspected truncation."""

    def __init__(
        self,
        *,
        reports: Sequence[ContextIntegrityReport] = (),
        prev_chars: int | None = None,
        prev_estimated_tokens: int | None = None,
        prev_backend_input_tokens: int | None = None,
    ) -> None:
        """Initialize monitor with optional restored checkpoint state."""
        self._reports: list[ContextIntegrityReport] = list(reports)
        self._prev_chars = prev_chars
        self._prev_estimated_tokens = prev_estimated_tokens
        self._prev_backend_input_tokens = prev_backend_input_tokens

    @property
    def reports(self) -> tuple[ContextIntegrityReport, ...]:
        """Return chronological context integrity check reports."""
        return tuple(self._reports)

    def clear(self) -> None:
        """Reset recorded history and baseline token counts."""
        self._reports.clear()
        self._prev_chars = None
        self._prev_estimated_tokens = None
        self._prev_backend_input_tokens = None

    def export_state(self) -> dict[str, Any]:
        """Serialize integrity monitor state for checkpointing."""
        return {
            "reports": [r.model_dump() for r in self._reports],
            "prev_chars": self._prev_chars,
            "prev_estimated_tokens": self._prev_estimated_tokens,
            "prev_backend_input_tokens": self._prev_backend_input_tokens,
        }

    @classmethod
    def from_state(cls, raw: dict[str, Any] | None) -> "ContextIntegrityMonitor":
        """Restore integrity monitor from checkpoint payload."""
        if not raw:
            return cls()
        reports = [
            ContextIntegrityReport.model_validate(item)
            for item in raw.get("reports", ())
        ]
        return cls(
            reports=reports,
            prev_chars=raw.get("prev_chars"),
            prev_estimated_tokens=raw.get("prev_estimated_tokens"),
            prev_backend_input_tokens=raw.get("prev_backend_input_tokens"),
        )

    def check_pre_request(
        self,
        *,
        tick: int,
        request_id: str,
        ctx_build: ContextBuildResult,
        configured_context_capacity_tokens: int | None,
        reserved_output_tokens: int,
    ) -> ContextIntegrityReport:
        """Determine request eligibility from token capacity and completion reserve."""
        warnings: list[str] = []
        status: ContextIntegrityStatus = "ok"
        can_proceed = True
        available_input: int | None = None

        if configured_context_capacity_tokens is not None:
            available_input = (
                configured_context_capacity_tokens - reserved_output_tokens
            )
            if available_input <= 0:
                can_proceed = False
                status = "confirmed_truncation"
                warnings.append(
                    f"Reserved completion tokens ({reserved_output_tokens}) meet "
                    f"or exceed configured context capacity "
                    f"({configured_context_capacity_tokens})."
                )
            elif ctx_build.estimated_input_tokens > available_input:
                # Estimated token counts are advisory only; backend accounting decides.
                warnings.append(
                    f"Advisory estimate: estimated input tokens "
                    f"({ctx_build.estimated_input_tokens}) exceed remaining input "
                    f"capacity ({available_input} of "
                    f"{configured_context_capacity_tokens} after "
                    f"{reserved_output_tokens} reserved completion tokens); "
                    "proceeding to backend."
                )

        return ContextIntegrityReport(
            tick=tick,
            request_id=request_id,
            status=status,
            can_proceed=can_proceed,
            available_input_tokens=available_input,
            submitted_message_count=ctx_build.message_count,
            submitted_context_chars=ctx_build.total_chars,
            estimated_input_tokens=ctx_build.estimated_input_tokens,
            configured_context_capacity_tokens=configured_context_capacity_tokens,
            reserved_output_tokens=reserved_output_tokens,
            transformations=list(ctx_build.transformations),
            backend_reported_truncation=False,
            warnings=warnings,
        )

    def check_post_response(
        self,
        *,
        tick: int,
        request_id: str,
        policy: ContextPolicy,
        ctx_build: ContextBuildResult,
        configured_context_capacity_tokens: int | None,
        reserved_output_tokens: int,
        backend_input_tokens: int | None,
        backend_cached_tokens: int | None,
        backend_reported_truncation: bool,
    ) -> ContextIntegrityReport:
        """Detect confirmed or suspected truncation using response usage metadata."""
        warnings: list[str] = []
        status: ContextIntegrityStatus = "ok"

        if backend_reported_truncation:
            status = "confirmed_truncation"
            warnings.append(
                "Backend reported explicit prompt truncation or context overflow."
            )

        if (
            configured_context_capacity_tokens is not None
            and backend_input_tokens is not None
            and (backend_input_tokens + reserved_output_tokens)
            > configured_context_capacity_tokens
        ):
            status = "confirmed_truncation"
            warnings.append(
                f"Backend input tokens ({backend_input_tokens}) plus reserved output "
                f"({reserved_output_tokens}) exceed capacity "
                f"({configured_context_capacity_tokens})."
            )

        if (
            status == "ok"
            and configured_context_capacity_tokens is not None
            and ctx_build.estimated_input_tokens
            > configured_context_capacity_tokens * 1.15
            and backend_input_tokens is not None
            and backend_input_tokens <= configured_context_capacity_tokens
        ):
            warnings.append(
                f"Advisory note: estimated tokens ({ctx_build.estimated_input_tokens}) "
                f"exceeded capacity ({configured_context_capacity_tokens}) while "
                f"backend reported {backend_input_tokens} authoritative tokens."
            )

        if (
            status == "ok"
            and policy is not ContextPolicy.STATELESS
            and ctx_build.dropped_turns == 0
        ):
            if backend_cached_tokens is not None and backend_cached_tokens > 0:
                effective_tokens = (backend_input_tokens or 0) + backend_cached_tokens
                if (
                    self._prev_chars is not None
                    and self._prev_backend_input_tokens is not None
                    and ctx_build.total_chars > self._prev_chars * 1.15 + 100
                    and effective_tokens < self._prev_backend_input_tokens * 0.80
                ):
                    status = "suspected_truncation"
                    warnings.append(
                        f"Effective input tokens ({effective_tokens} incl. "
                        f"{backend_cached_tokens} cached) dropped unexpectedly while "
                        "submitted context grew."
                    )
                else:
                    warnings.append(
                        f"Prompt cache reported {backend_cached_tokens} cached tokens."
                    )
            else:
                if (
                    self._prev_chars is not None
                    and self._prev_backend_input_tokens is not None
                    and backend_input_tokens is not None
                    and ctx_build.total_chars > self._prev_chars * 1.10 + 100
                    and backend_input_tokens < self._prev_backend_input_tokens * 0.85
                ):
                    status = "suspected_truncation"
                    warnings.append(
                        f"Backend input tokens dropped from "
                        f"{self._prev_backend_input_tokens} to {backend_input_tokens} "
                        f"while submitted chars grew from {self._prev_chars} to "
                        f"{ctx_build.total_chars}."
                    )
                elif (
                    backend_input_tokens is not None
                    and ctx_build.estimated_input_tokens >= 200
                    and backend_input_tokens < ctx_build.estimated_input_tokens * 0.45
                ):
                    warnings.append(
                        f"Advisory note: backend input tokens ({backend_input_tokens}) "
                        f"are lower than advisory estimate "
                        f"({ctx_build.estimated_input_tokens})."
                    )

        available_input = (
            configured_context_capacity_tokens - reserved_output_tokens
            if configured_context_capacity_tokens is not None
            else None
        )
        report = ContextIntegrityReport(
            tick=tick,
            request_id=request_id,
            status=status,
            can_proceed=not backend_reported_truncation,
            available_input_tokens=available_input,
            submitted_message_count=ctx_build.message_count,
            submitted_context_chars=ctx_build.total_chars,
            estimated_input_tokens=ctx_build.estimated_input_tokens,
            backend_input_tokens=backend_input_tokens,
            backend_cached_tokens=backend_cached_tokens,
            configured_context_capacity_tokens=configured_context_capacity_tokens,
            reserved_output_tokens=reserved_output_tokens,
            transformations=list(ctx_build.transformations),
            backend_reported_truncation=backend_reported_truncation,
            warnings=warnings,
        )
        self._reports.append(report)
        self._prev_chars = ctx_build.total_chars
        self._prev_estimated_tokens = ctx_build.estimated_input_tokens
        if backend_input_tokens is not None:
            effective = backend_input_tokens + (backend_cached_tokens or 0)
            self._prev_backend_input_tokens = effective
        return report

    def summary(self) -> dict[str, Any]:
        """Summarize cumulative context integrity checks and latest telemetry."""
        latest = self._reports[-1].model_dump() if self._reports else None
        confirmed = sum(1 for r in self._reports if r.status == "confirmed_truncation")
        suspected = sum(1 for r in self._reports if r.status == "suspected_truncation")
        warnings = [
            {"tick": r.tick, "status": r.status, "warnings": list(r.warnings)}
            for r in self._reports
            if r.warnings
        ]
        return {
            "total_checks": len(self._reports),
            "confirmed_truncation_count": confirmed,
            "suspected_truncation_count": suspected,
            "status": latest["status"] if latest is not None else "ok",
            "latest": latest,
            "warning_history": warnings[-10:],
        }


class ContextManager:
    """Manages participant context under explicit full, bounded, or stateless rules."""

    def __init__(
        self,
        config: ContextConfig,
        system_prompt: str,
        *,
        turns: list[ContextTurn] | None = None,
    ) -> None:
        """Initialize context manager with explicit policy and system instructions."""
        self._config = config
        self._system_prompt = system_prompt
        self._turns: list[ContextTurn] = list(turns) if turns is not None else []

    @property
    def system_prompt(self) -> str:
        """Return participant system instructions."""
        return self._system_prompt

    @property
    def turns(self) -> tuple[ContextTurn, ...]:
        """Return stored conversation turns."""
        return tuple(self._turns)

    def clone_isolated(self) -> "ContextManager":
        """Create an independent copy for isolated evaluation runs."""
        return ContextManager(
            self._config,
            self._system_prompt,
            turns=list(self._turns),
        )

    def clear(self) -> None:
        """Clear stored conversation turns."""
        self._turns.clear()

    def build_messages(self, current_user_content: str) -> ContextBuildResult:
        """Construct exact InferenceMessages according to the configured policy."""
        system_msg = InferenceMessage(role="system", content=self._system_prompt)
        current_msg = InferenceMessage(role="user", content=current_user_content)
        base_chars = len(system_msg.content) + len(current_msg.content)

        if self._config.policy is ContextPolicy.STATELESS:
            messages = (system_msg, current_msg)
            transforms = (
                (f"stateless_history_omitted:{len(self._turns)}",)
                if self._turns
                else ()
            )
            return ContextBuildResult(
                messages=messages,
                dropped_turns=len(self._turns),
                total_chars=base_chars,
                message_count=len(messages),
                estimated_input_tokens=estimate_tokens(messages),
                transformations=transforms,
            )

        if self._config.policy is ContextPolicy.FULL:
            messages_list: list[InferenceMessage] = [system_msg]
            total_chars = base_chars
            for turn in self._turns:
                messages_list.append(
                    InferenceMessage(role="user", content=turn.user_content)
                )
                messages_list.append(
                    InferenceMessage(role="assistant", content=turn.assistant_content)
                )
                total_chars += len(turn.user_content) + len(turn.assistant_content)
            messages_list.append(current_msg)
            built = tuple(messages_list)
            return ContextBuildResult(
                messages=built,
                dropped_turns=0,
                total_chars=total_chars,
                message_count=len(built),
                estimated_input_tokens=estimate_tokens(built),
                transformations=(),
            )

        # BOUNDED policy: keep newest turns up to max_turns without char truncation.
        candidate_turns = list(self._turns[-self._config.max_turns :])
        turn_window_dropped = len(self._turns) - len(candidate_turns)

        transforms_list: list[str] = []
        if turn_window_dropped > 0:
            transforms_list.append(f"bounded_turn_window_dropped:{turn_window_dropped}")

        messages_list = [system_msg]
        total_chars = base_chars
        for turn in candidate_turns:
            messages_list.append(
                InferenceMessage(role="user", content=turn.user_content)
            )
            messages_list.append(
                InferenceMessage(role="assistant", content=turn.assistant_content)
            )
            total_chars += len(turn.user_content) + len(turn.assistant_content)
        messages_list.append(current_msg)
        built = tuple(messages_list)
        return ContextBuildResult(
            messages=built,
            dropped_turns=turn_window_dropped,
            total_chars=total_chars,
            message_count=len(built),
            estimated_input_tokens=estimate_tokens(built),
            transformations=tuple(transforms_list),
        )

    def record_turn(
        self,
        *,
        tick: int,
        user_content: str,
        assistant_content: str,
        disable_writes: bool = False,
    ) -> bool:
        """Record a completed exchange unless writes are disabled or stateless."""
        if disable_writes or self._config.policy is ContextPolicy.STATELESS:
            return False
        self._turns.append(
            ContextTurn(
                tick=tick,
                user_content=user_content,
                assistant_content=assistant_content,
            )
        )
        return True
