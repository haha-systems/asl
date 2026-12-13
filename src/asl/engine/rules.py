"""Rule and action handler protocols for scenario definitions."""

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from asl.engine.changes import StateChange
from asl.engine.errors import ScenarioConfigurationError
from asl.engine.types import Action, StateSnapshot, validate_identifier


@dataclass(frozen=True, slots=True)
class RuleContext:
    """Read-only context passed to simulation rules during one step."""

    state: StateSnapshot
    time_step: float
    rng: random.Random


@dataclass(frozen=True, slots=True)
class RuleMetadata:
    """Summary metadata for a registered simulation rule."""

    rule_id: str
    priority: int


class SimulationRule(Protocol):
    """Protocol for scenario rules that propose state changes."""

    @property
    def rule_id(self) -> str:
        """Return the unique rule identifier."""
        ...

    @property
    def priority(self) -> int:
        """Return the rule evaluation priority (lower evaluates first)."""
        ...

    def evaluate(self, context: RuleContext) -> Sequence[StateChange]:
        """Evaluate the current state snapshot and return proposed changes."""
        ...


@dataclass(frozen=True, slots=True)
class FunctionRule:
    """Simulation rule backed by a plain callable."""

    rule_id: str
    evaluator: Callable[[RuleContext], Sequence[StateChange]]
    priority: int = 0

    def __post_init__(self) -> None:
        """Validate rule identifier and priority type."""
        object.__setattr__(
            self,
            "rule_id",
            validate_identifier(
                self.rule_id,
                "rule_id",
                error_cls=ScenarioConfigurationError,
            ),
        )
        if isinstance(self.priority, bool) or not isinstance(self.priority, int):
            raise ScenarioConfigurationError(
                f"priority must be an int, not {type(self.priority).__name__}."
            )

    def evaluate(self, context: RuleContext) -> Sequence[StateChange]:
        """Invoke the evaluator callable with the rule context."""
        return self.evaluator(context)


@dataclass(frozen=True, slots=True)
class ActionContext:
    """Context passed to action handlers during action execution."""

    state: StateSnapshot
    time_step: float
    rng: random.Random


class ActionHandler(Protocol):
    """Protocol for handlers that validate and execute component actions."""

    def validate(self, state: StateSnapshot, action: Action) -> str | None:
        """Return an error reason string if invalid, or None when valid."""
        ...

    def execute(
        self,
        context: ActionContext,
        action: Action,
    ) -> Sequence[StateChange]:
        """Return state changes produced by executing the validated action."""
        ...


@dataclass(frozen=True, slots=True)
class FunctionActionHandler:
    """Action handler backed by validator and executor callables."""

    validator: Callable[[StateSnapshot, Action], str | None]
    executor: Callable[[ActionContext, Action], Sequence[StateChange]]

    def validate(self, state: StateSnapshot, action: Action) -> str | None:
        """Invoke the validator callable."""
        return self.validator(state, action)

    def execute(
        self,
        context: ActionContext,
        action: Action,
    ) -> Sequence[StateChange]:
        """Invoke the executor callable."""
        return self.executor(context, action)
