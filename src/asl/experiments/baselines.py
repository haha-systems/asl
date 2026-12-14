"""Deterministic causal prediction baselines for model comparison."""

from collections.abc import Sequence
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel

from asl.engine import Observation, PropertyValue
from asl.experiments.protocol import EvaluationTarget

type BaselineName = Literal["persistence", "linear_extrapolation"]
type BaselineStatus = Literal[
    "pending",
    "evaluated",
    "unavailable",
    "unresolved",
    "invalidated",
]


def lookup_observable_value(
    observation: Observation,
    component_id: str,
    property_name: str,
) -> PropertyValue | None:
    """Read an observable value from Observation without accessing ground truth."""
    if component_id == "resources":
        return observation.resources.get(property_name)
    comp = observation.components.get(component_id)
    if comp is None:
        return None
    if property_name == "operating_state":
        return comp.operating_state
    return comp.properties.get(property_name)


def normalize_direction(raw: PropertyValue | None) -> str | None:
    """Normalize directional prediction strings to up, down, or steady."""
    if not isinstance(raw, str):
        return None
    lowered = raw.strip().lower()
    if lowered in ("up", "increase", "increasing", "rising", "higher"):
        return "up"
    if lowered in ("down", "decrease", "decreasing", "falling", "lower"):
        return "down"
    if lowered in ("steady", "unchanged", "same", "flat", "stable"):
        return "steady"
    return None


class ObservedPoint(BaseModel):
    """Single historical participant-visible measurement at a simulation tick."""

    tick: int
    value: PropertyValue


class BaselinePredictionRecord(BaseModel):
    """Pre-outcome baseline prediction linked to target, horizon, and outcome."""

    baseline_prediction_id: str
    baseline_name: BaselineName
    created_tick: int
    target_tick: int
    observation_id: str
    target_id: str | None = None
    component_id: str
    property_name: str
    unit: str = ""
    kind: Literal["numerical", "directional", "categorical"]
    horizon_ticks: int = 1
    tolerance: float | None = None
    expected_value: PropertyValue | None = None
    baseline_value: PropertyValue | None = None
    actual_value: PropertyValue | None = None
    error: float | None = None
    signed_error: float | None = None
    within_tolerance: bool | None = None
    exact_match: bool | None = None
    directional_correct: bool | None = None
    correct: bool | None = None
    status: BaselineStatus = "pending"
    unavailable_reason: str | None = None
    evaluated_tick: int | None = None


class BaselinePredictor:
    """Generates causal persistence and linear-extrapolation predictions."""

    def __init__(
        self,
        history: dict[tuple[str, str], list[ObservedPoint]] | None = None,
    ) -> None:
        """Initialize baseline predictor with optional saved observation history."""
        self._history: dict[tuple[str, str], list[ObservedPoint]] = (
            {key: list(points) for key, points in history.items()}
            if history is not None
            else {}
        )

    def clear(self) -> None:
        """Remove all stored observation history."""
        self._history.clear()

    def record_observation(self, observation: Observation) -> None:
        """Store participant-visible values at observation.tick for causal baselines."""
        tick = observation.tick
        for res_name, res_val in observation.resources.items():
            self._append_point(("resources", res_name), tick, res_val)
        for comp_id, comp in observation.components.items():
            self._append_point((comp_id, "operating_state"), tick, comp.operating_state)
            for prop_name, prop_val in comp.properties.items():
                self._append_point((comp_id, prop_name), tick, prop_val)

    def _append_point(
        self,
        key: tuple[str, str],
        tick: int,
        value: PropertyValue,
    ) -> None:
        """Append or replace an observation point while preserving tick ordering."""
        points = self._history.setdefault(key, [])
        for idx, existing in enumerate(points):
            if existing.tick == tick:
                points[idx] = ObservedPoint(tick=tick, value=value)
                return
        points.append(ObservedPoint(tick=tick, value=value))
        points.sort(key=lambda item: item.tick)

    def export_history(self) -> dict[str, list[dict[str, object]]]:
        """Serialize observation history into a JSON-safe structure."""
        return {
            f"{comp_id}:{prop}": [pt.model_dump() for pt in points]
            for (comp_id, prop), points in sorted(self._history.items())
        }

    @classmethod
    def from_history(
        cls,
        raw: dict[str, Sequence[dict[str, object]]],
    ) -> "BaselinePredictor":
        """Restore a BaselinePredictor from serialized checkpoint history."""
        history: dict[tuple[str, str], list[ObservedPoint]] = {}
        for flat_key, raw_points in raw.items():
            if ":" not in flat_key:
                continue
            comp_id, prop = flat_key.split(":", 1)
            history[(comp_id, prop)] = [
                ObservedPoint.model_validate(item) for item in raw_points
            ]
        return cls(history=history)

    def generate_for_target(
        self,
        target: EvaluationTarget,
        observation: Observation,
    ) -> tuple[BaselinePredictionRecord, BaselinePredictionRecord]:
        """Produce persistence and linear extrapolation records before step()."""
        current_val = lookup_observable_value(
            observation,
            target.component_id,
            target.property_name,
        )
        persistence = self._build_persistence(target, observation, current_val)
        linear = self._build_linear(target, observation, current_val)
        return persistence, linear

    def _build_persistence(
        self,
        target: EvaluationTarget,
        observation: Observation,
        current_val: PropertyValue | None,
    ) -> BaselinePredictionRecord:
        """Predict that the current observed value remains unchanged."""
        expected: PropertyValue | None = None
        unavailable_reason: str | None = None
        status: BaselineStatus = "pending"

        if current_val is None:
            status = "unavailable"
            unavailable_reason = "Target value absent from current observation."
        elif target.kind == "numerical":
            if isinstance(current_val, bool) or not isinstance(
                current_val, (int, float)
            ):
                status = "unavailable"
                unavailable_reason = "Current observation value is not numeric."
            else:
                expected = float(current_val)
        elif target.kind == "directional":
            if isinstance(current_val, bool) or not isinstance(
                current_val, (int, float)
            ):
                status = "unavailable"
                unavailable_reason = (
                    "Directional persistence requires a numeric baseline."
                )
            else:
                expected = "steady"
        else:
            expected = current_val

        return BaselinePredictionRecord(
            baseline_prediction_id=str(uuid4()),
            baseline_name="persistence",
            created_tick=observation.tick,
            target_tick=observation.tick + target.horizon_ticks,
            observation_id=observation.observation_id,
            target_id=target.target_id,
            component_id=target.component_id,
            property_name=target.property_name,
            unit=target.unit,
            kind=target.kind,
            horizon_ticks=target.horizon_ticks,
            tolerance=target.tolerance,
            expected_value=expected,
            baseline_value=current_val,
            status=status,
            unavailable_reason=unavailable_reason,
        )

    def _build_linear(
        self,
        target: EvaluationTarget,
        observation: Observation,
        current_val: PropertyValue | None,
    ) -> BaselinePredictionRecord:
        """Extrapolate from the two latest causal observations up to tick."""
        expected: PropertyValue | None = None
        unavailable_reason: str | None = None
        status: BaselineStatus = "pending"

        if target.kind == "categorical":
            status = "unavailable"
            unavailable_reason = (
                "Linear extrapolation requires a numerical physical quantity."
            )
        else:
            # Causal filter: exclude any point recorded at a future tick.
            raw_points = self._history.get(
                (target.component_id, target.property_name), ()
            )
            numeric_points: list[tuple[int, float]] = [
                (pt.tick, float(pt.value))
                for pt in raw_points
                if pt.tick <= observation.tick
                and not isinstance(pt.value, bool)
                and isinstance(pt.value, (int, float))
            ]
            # Include the current observation if not already appended yet.
            if (
                current_val is not None
                and not isinstance(current_val, bool)
                and isinstance(current_val, (int, float))
                and all(t != observation.tick for t, _ in numeric_points)
            ):
                numeric_points.append((observation.tick, float(current_val)))
                numeric_points.sort(key=lambda item: item[0])

            if len(numeric_points) < 2:
                status = "unavailable"
                unavailable_reason = (
                    "Insufficient historical observations "
                    "(requires at least 2 distinct ticks)."
                )
            else:
                t1, v1 = numeric_points[-2]
                t2, v2 = numeric_points[-1]
                dt = t2 - t1
                if dt <= 0:
                    status = "unavailable"
                    unavailable_reason = (
                        "Linear extrapolation requires strictly increasing ticks."
                    )
                else:
                    slope = (v2 - v1) / dt
                    projected = v2 + slope * target.horizon_ticks
                    if target.kind == "numerical":
                        expected = projected
                    else:
                        diff = projected - v2
                        tol = max(1e-9, 1e-4 * max(abs(v2), 1.0))
                        if diff > tol:
                            expected = "up"
                        elif diff < -tol:
                            expected = "down"
                        else:
                            expected = "steady"

        return BaselinePredictionRecord(
            baseline_prediction_id=str(uuid4()),
            baseline_name="linear_extrapolation",
            created_tick=observation.tick,
            target_tick=observation.tick + target.horizon_ticks,
            observation_id=observation.observation_id,
            target_id=target.target_id,
            component_id=target.component_id,
            property_name=target.property_name,
            unit=target.unit,
            kind=target.kind,
            horizon_ticks=target.horizon_ticks,
            tolerance=target.tolerance,
            expected_value=expected,
            baseline_value=current_val,
            status=status,
            unavailable_reason=unavailable_reason,
        )
