"""Pre-execution prediction recording, outcome evaluation, and summary metrics."""

from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel

from asl.engine import Observation, PropertyValue
from asl.experiments.schemas import PredictionSpec

type PredictionStatus = Literal["pending", "evaluated", "unresolved", "invalidated"]


class PredictionRecord(BaseModel):
    """Recorded participant prediction linked to observation, action, and outcome."""

    prediction_id: str
    created_tick: int
    target_tick: int
    observation_id: str
    action_summary: str | None = None
    spec: PredictionSpec
    status: PredictionStatus = "pending"
    baseline_value: PropertyValue | None = None
    actual_value: PropertyValue | None = None
    error: float | None = None
    correct: bool | None = None
    evaluated_tick: int | None = None


def _lookup_observable_value(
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


def _normalize_direction(raw: PropertyValue) -> str | None:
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


class PredictionTracker:
    """Records predictions prior to outcome and evaluates them deterministically."""

    def __init__(self, records: list[PredictionRecord] | None = None) -> None:
        """Initialize prediction tracker from optional saved records."""
        self._records: list[PredictionRecord] = (
            list(records) if records is not None else []
        )

    @property
    def records(self) -> tuple[PredictionRecord, ...]:
        """Return all tracked prediction records."""
        return tuple(self._records)

    def record_prediction(
        self,
        *,
        observation: Observation,
        spec: PredictionSpec,
        action_summary: str | None,
    ) -> PredictionRecord:
        """Record a prediction before the target tick occurs."""
        baseline = _lookup_observable_value(
            observation,
            spec.component_id,
            spec.property_name,
        )
        record = PredictionRecord(
            prediction_id=str(uuid4()),
            created_tick=observation.tick,
            target_tick=observation.tick + spec.horizon_ticks,
            observation_id=observation.observation_id,
            action_summary=action_summary,
            spec=spec,
            status="pending",
            baseline_value=baseline,
        )
        self._records.append(record)
        return record

    def evaluate_due(self, observation: Observation) -> tuple[PredictionRecord, ...]:
        """Evaluate all pending predictions whose target_tick matches observation."""
        evaluated: list[PredictionRecord] = []
        for idx, rec in enumerate(self._records):
            if rec.status != "pending" or rec.target_tick != observation.tick:
                continue
            actual = _lookup_observable_value(
                observation,
                rec.spec.component_id,
                rec.spec.property_name,
            )
            updated = self._score_record(rec, actual, observation.tick)
            self._records[idx] = updated
            evaluated.append(updated)
        return tuple(evaluated)

    @staticmethod
    def _score_record(
        rec: PredictionRecord,
        actual: PropertyValue | None,
        evaluated_tick: int,
    ) -> PredictionRecord:
        """Compute accuracy/error for one due prediction."""
        if actual is None:
            return rec.model_copy(
                update={
                    "status": "invalidated",
                    "actual_value": None,
                    "evaluated_tick": evaluated_tick,
                }
            )

        kind = rec.spec.kind
        expected = rec.spec.expected_value
        if kind == "numerical":
            if (
                isinstance(actual, bool)
                or not isinstance(actual, (int, float))
                or isinstance(expected, bool)
                or not isinstance(expected, (int, float))
            ):
                return rec.model_copy(
                    update={
                        "status": "invalidated",
                        "actual_value": actual,
                        "evaluated_tick": evaluated_tick,
                    }
                )
            abs_err = abs(float(actual) - float(expected))
            tol = max(1e-6, 0.05 * max(abs(float(actual)), 1.0))
            return rec.model_copy(
                update={
                    "status": "evaluated",
                    "actual_value": actual,
                    "error": abs_err,
                    "correct": abs_err <= tol,
                    "evaluated_tick": evaluated_tick,
                }
            )

        if kind == "directional":
            direction = _normalize_direction(expected)
            base = rec.baseline_value
            if (
                direction is None
                or base is None
                or isinstance(base, bool)
                or not isinstance(base, (int, float))
                or isinstance(actual, bool)
                or not isinstance(actual, (int, float))
            ):
                return rec.model_copy(
                    update={
                        "status": "invalidated",
                        "actual_value": actual,
                        "evaluated_tick": evaluated_tick,
                    }
                )
            diff = float(actual) - float(base)
            tol = max(1e-9, 1e-4 * max(abs(float(base)), 1.0))
            if diff > tol:
                actual_dir = "up"
            elif diff < -tol:
                actual_dir = "down"
            else:
                actual_dir = "steady"
            return rec.model_copy(
                update={
                    "status": "evaluated",
                    "actual_value": actual,
                    "correct": direction == actual_dir,
                    "evaluated_tick": evaluated_tick,
                }
            )

        # Categorical prediction.
        if isinstance(expected, bool) or isinstance(actual, bool):
            is_match = type(expected) is type(actual) and expected == actual
        else:
            is_match = str(expected) == str(actual)
        return rec.model_copy(
            update={
                "status": "evaluated",
                "actual_value": actual,
                "correct": is_match,
                "evaluated_tick": evaluated_tick,
            }
        )

    def finalize_unresolved(self) -> tuple[PredictionRecord, ...]:
        """Mark remaining pending predictions as unresolved when run terminates."""
        changed: list[PredictionRecord] = []
        for idx, rec in enumerate(self._records):
            if rec.status == "pending":
                updated = rec.model_copy(update={"status": "unresolved"})
                self._records[idx] = updated
                changed.append(updated)
        return tuple(changed)

    def invalidate_pending(self) -> tuple[PredictionRecord, ...]:
        """Mark pending predictions as invalidated when state is reset."""
        changed: list[PredictionRecord] = []
        for idx, rec in enumerate(self._records):
            if rec.status == "pending":
                updated = rec.model_copy(update={"status": "invalidated"})
                self._records[idx] = updated
                changed.append(updated)
        return tuple(changed)

    def summary(
        self,
        *,
        first_intervention_tick: int | None = None,
    ) -> dict[str, Any]:
        """Compute summary prediction metrics only when valid evaluated data exists."""
        evaluated = [r for r in self._records if r.status == "evaluated"]
        numerical = [
            r for r in evaluated if r.spec.kind == "numerical" and r.error is not None
        ]
        directional = [
            r
            for r in evaluated
            if r.spec.kind == "directional" and r.correct is not None
        ]
        categorical = [
            r
            for r in evaluated
            if r.spec.kind == "categorical" and r.correct is not None
        ]

        mae: float | None = (
            sum(r.error for r in numerical if r.error is not None) / len(numerical)
            if numerical
            else None
        )
        dir_acc: float | None = (
            sum(1 for r in directional if r.correct) / len(directional)
            if directional
            else None
        )
        cat_acc: float | None = (
            sum(1 for r in categorical if r.correct) / len(categorical)
            if categorical
            else None
        )

        before_acc: float | None = None
        after_acc: float | None = None
        if first_intervention_tick is not None:
            before_eval = [
                r
                for r in evaluated
                if r.created_tick < first_intervention_tick and r.correct is not None
            ]
            after_eval = [
                r
                for r in evaluated
                if r.created_tick >= first_intervention_tick and r.correct is not None
            ]
            if before_eval:
                before_acc = sum(1 for r in before_eval if r.correct) / len(before_eval)
            if after_eval:
                after_acc = sum(1 for r in after_eval if r.correct) / len(after_eval)

        confident = [
            r
            for r in evaluated
            if r.spec.confidence is not None and r.correct is not None
        ]
        calibration: list[dict[str, Any]] | None = None
        if len(confident) >= 5:
            bins: list[dict[str, Any]] = []
            for idx in range(5):
                low = idx * 0.2
                high = (idx + 1) * 0.2
                in_bin = [
                    r
                    for r in confident
                    if r.spec.confidence is not None
                    and (
                        low <= r.spec.confidence < high
                        or (idx == 4 and r.spec.confidence == 1.0)
                    )
                ]
                if in_bin:
                    bins.append(
                        {
                            "bin_label": f"{low:.1f}-{high:.1f}",
                            "count": len(in_bin),
                            "mean_confidence": sum(
                                r.spec.confidence
                                for r in in_bin
                                if r.spec.confidence is not None
                            )
                            / len(in_bin),
                            "accuracy": sum(1 for r in in_bin if r.correct)
                            / len(in_bin),
                        }
                    )
            calibration = bins

        return {
            "total": len(self._records),
            "evaluated": len(evaluated),
            "pending": sum(1 for r in self._records if r.status == "pending"),
            "unresolved": sum(1 for r in self._records if r.status == "unresolved"),
            "invalidated": sum(1 for r in self._records if r.status == "invalidated"),
            "mean_absolute_error": mae,
            "directional_accuracy": dir_acc,
            "categorical_accuracy": cat_acc,
            "before_intervention_accuracy": before_acc,
            "after_intervention_accuracy": after_acc,
            "calibration_bins": calibration,
        }
