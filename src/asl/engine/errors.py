"""Exception types for the common simulation engine."""


class SimulationError(Exception):
    """Base error for simulation engine failures."""


class ScenarioConfigurationError(SimulationError):
    """Error raised when a scenario configuration is invalid."""


class StateChangeError(SimulationError):
    """Error raised when a state change proposal is invalid."""


class ConflictingStateChangeError(StateChangeError):
    """Error raised when two or more state changes conflict on one target."""

    def __init__(
        self,
        message: str,
        *,
        target: tuple[str, ...],
        sources: tuple[str, ...],
    ) -> None:
        """Initialize the conflict error with target and source metadata."""
        super().__init__(message)
        self.target: tuple[str, ...] = target
        self.sources: tuple[str, ...] = sources


class ReplayError(SimulationError):
    """Error raised when a deterministic replay request is invalid."""


class CheckpointError(SimulationError):
    """Error raised when a checkpoint is invalid or incompatible."""


class InterventionError(SimulationError):
    """Error raised when a scheduled intervention is invalid."""
