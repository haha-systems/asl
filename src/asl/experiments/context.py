"""Explicit, observable participant conversation context management."""

from dataclasses import dataclass

from pydantic import BaseModel

from asl.experiments.protocol import ContextConfig, ContextPolicy
from asl.inference import InferenceMessage


class ContextTurn(BaseModel):
    """One recorded user/assistant exchange stored in participant context."""

    tick: int
    user_content: str
    assistant_content: str


@dataclass(frozen=True, slots=True)
class ContextBuildResult:
    """Exact messages built for one inference request plus accounting metadata."""

    messages: tuple[InferenceMessage, ...]
    dropped_turns: int
    total_chars: int
    budget_exceeded: bool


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
            return ContextBuildResult(
                messages=(system_msg, current_msg),
                dropped_turns=len(self._turns),
                total_chars=base_chars,
                budget_exceeded=base_chars > self._config.max_chars,
            )

        if self._config.policy is ContextPolicy.FULL:
            messages: list[InferenceMessage] = [system_msg]
            total_chars = base_chars
            for turn in self._turns:
                messages.append(
                    InferenceMessage(role="user", content=turn.user_content)
                )
                messages.append(
                    InferenceMessage(role="assistant", content=turn.assistant_content)
                )
                total_chars += len(turn.user_content) + len(turn.assistant_content)
            messages.append(current_msg)
            return ContextBuildResult(
                messages=tuple(messages),
                dropped_turns=0,
                total_chars=total_chars,
                budget_exceeded=total_chars > self._config.max_chars,
            )

        # BOUNDED policy: keep newest turns up to max_turns and max_chars.
        candidate_turns = list(self._turns[-self._config.max_turns :])
        dropped = len(self._turns) - len(candidate_turns)
        while candidate_turns:
            turns_chars = sum(
                len(t.user_content) + len(t.assistant_content) for t in candidate_turns
            )
            if base_chars + turns_chars <= self._config.max_chars:
                break
            candidate_turns.pop(0)
            dropped += 1

        messages = [system_msg]
        total_chars = base_chars
        for turn in candidate_turns:
            messages.append(InferenceMessage(role="user", content=turn.user_content))
            messages.append(
                InferenceMessage(role="assistant", content=turn.assistant_content)
            )
            total_chars += len(turn.user_content) + len(turn.assistant_content)
        messages.append(current_msg)
        return ContextBuildResult(
            messages=tuple(messages),
            dropped_turns=dropped,
            total_chars=total_chars,
            budget_exceeded=total_chars > self._config.max_chars,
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
