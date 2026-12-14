"""Pre-execution prediction recording, validation, scoring, and metrics."""

import math
from collections.abc import Sequence
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel

from asl.engine import Observation, PropertyValue
from asl.experiments.baselines import (
    BaselineName,
    BaselinePredictionRecord,
    BaselinePredictor,
    lookup_observable_value,
    normalize_direction,
)
from asl.experiments.protocol import EvaluationTarget
from asl.experiments.schemas import PredictionSpec

type PredictionStatus = Literal[
    "pending",
    "evaluated",
    "unresolved",
    "invalidated",
    "missing",
    "abstained",
    "invalid",
    "duplicate",
]


class PredictionRecord(BaseModel):
    """Recorded participant prediction linked to observation, action, and outcome."""

    prediction_id: str
    created_tick: int
    target_tick: int
    observation_id: str
    action_summary: str | None = None
    spec: PredictionSpec
    unit: str = ""
    tolerance: float | None = None
    mandatory: bool = False
    validation_error: str | None = None
    status: PredictionStatus = "pending"
    baseline_value: PropertyValue | None = None
    actual_value: PropertyValue | None = None
    error: float | None = None
    signed_error: float | None = None
    within_tolerance: bool | None = None
    exact_match: bool | None = None
    directional_correct: bool | None = None
    correct: bool | None = None
    evaluated_tick: int | None = None


def _numeric_direction(
    current: float,
    baseline: float,
) -> Literal["up", "down", "steady"]:
    """Classify a numeric change relative to baseline using a scaled deadband."""
    diff = current - baseline
    tol = max(1e-9, 1e-4 * max(abs(baseline), 1.0))
    if diff > tol:
        return "up"
    if diff < -tol:
        return "down"
    return "steady"


def _compute_score_fields(
    *,
    kind: Literal["numerical", "directional", "categorical"],
    expected: PropertyValue | None,
    baseline: PropertyValue | None,
    actual: PropertyValue | None,
    tolerance: float | None,
    evaluated_tick: int,
) -> dict[str, object]:
    """Score one due participant or baseline prediction against an observed outcome."""
    if actual is None or expected is None:
        return {
            "status": "invalidated",
            "actual_value": actual,
            "evaluated_tick": evaluated_tick,
        }

    if kind == "numerical":
        if (
            isinstance(actual, bool)
            or not isinstance(actual, (int, float))
            or isinstance(expected, bool)
            or not isinstance(expected, (int, float))
        ):
            return {
                "status": "invalidated",
                "actual_value": actual,
                "evaluated_tick": evaluated_tick,
            }
        pred_f = float(expected)
        act_f = float(actual)
        signed_err = pred_f - act_f
        abs_err = abs(signed_err)
        tol = (
            tolerance
            if tolerance is not None
            else max(1e-6, 0.05 * max(abs(act_f), 1.0))
        )
        within_tol = abs_err <= tol
        exact = abs_err <= 1e-9
        dir_correct: bool | None = None
        if (
            baseline is not None
            and not isinstance(baseline, bool)
            and isinstance(baseline, (int, float))
        ):
            base_f = float(baseline)
            dir_correct = _numeric_direction(pred_f, base_f) == _numeric_direction(
                act_f, base_f
            )
        return {
            "status": "evaluated",
            "actual_value": actual,
            "error": abs_err,
            "signed_error": signed_err,
            "within_tolerance": within_tol,
            "exact_match": exact,
            "directional_correct": dir_correct,
            "correct": within_tol,
            "evaluated_tick": evaluated_tick,
        }

    if kind == "directional":
        direction = normalize_direction(expected)
        if (
            direction is None
            or baseline is None
            or isinstance(baseline, bool)
            or not isinstance(baseline, (int, float))
            or isinstance(actual, bool)
            or not isinstance(actual, (int, float))
        ):
            return {
                "status": "invalidated",
                "actual_value": actual,
                "evaluated_tick": evaluated_tick,
            }
        actual_dir = _numeric_direction(float(actual), float(baseline))
        matched = direction == actual_dir
        return {
            "status": "evaluated",
            "actual_value": actual,
            "within_tolerance": matched,
            "exact_match": matched,
            "directional_correct": matched,
            "correct": matched,
            "evaluated_tick": evaluated_tick,
        }

    if isinstance(expected, bool) or isinstance(actual, bool):
        is_match = type(expected) is type(actual) and expected == actual
    else:
        is_match = str(expected) == str(actual)
    return {
        "status": "evaluated",
        "actual_value": actual,
        "within_tolerance": is_match,
        "exact_match": is_match,
        "correct": is_match,
        "evaluated_tick": evaluated_tick,
    }


def _compute_calibration_bins(
    records: Sequence[PredictionRecord],
) -> list[dict[str, object]] | None:
    """Compute confidence calibration bins when at least 5 confident items exist."""
    confident = [
        r
        for r in records
        if r.status == "evaluated"
        and r.spec.confidence is not None
        and r.correct is not None
    ]
    if len(confident) < 5:
        return None
    bins: list[dict[str, object]] = []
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
                    "accuracy": sum(1 for r in in_bin if r.correct) / len(in_bin),
                }
            )
    return bins


def _slot_key(rec: PredictionRecord | BaselinePredictionRecord) -> tuple[int, str, str]:
    """Identify one unique target slot at a created tick."""
    target_label = (
        rec.spec.target_id if isinstance(rec, PredictionRecord) else rec.target_id
    )
    prop_label = (
        f"{rec.spec.component_id}.{rec.spec.property_name}"
        if isinstance(rec, PredictionRecord)
        else f"{rec.component_id}.{rec.property_name}"
    )
    horizon = (
        rec.spec.horizon_ticks
        if isinstance(rec, PredictionRecord)
        else rec.horizon_ticks
    )
    return (rec.created_tick, target_label or prop_label, f"{prop_label}:{horizon}")


def _compute_slice_metrics(
    records: Sequence[PredictionRecord],
) -> dict[str, object]:
    """Compute homogeneous coverage, abstention, error, and accuracy metrics."""
    evaluated = [r for r in records if r.status == "evaluated"]
    missing = [r for r in records if r.status == "missing"]
    abstained = [r for r in records if r.status == "abstained"]
    invalid = [r for r in records if r.status == "invalid"]
    duplicate = [r for r in records if r.status == "duplicate"]
    pending = [r for r in records if r.status == "pending"]
    unresolved = [r for r in records if r.status == "unresolved"]
    invalidated = [r for r in records if r.status == "invalidated"]

    unique_slots = {_slot_key(r) for r in records}
    expected_count = len(unique_slots)
    evaluated_slots = {_slot_key(r) for r in evaluated}
    abstained_slots = {_slot_key(r) for r in abstained}
    missing_slots = {_slot_key(r) for r in missing}

    coverage = len(evaluated_slots) / expected_count if expected_count > 0 else None
    abstention_rate = (
        len(abstained_slots) / expected_count if expected_count > 0 else None
    )
    missing_rate = len(missing_slots) / expected_count if expected_count > 0 else None

    abs_errors = [r.error for r in evaluated if r.error is not None]
    signed_errors = [r.signed_error for r in evaluated if r.signed_error is not None]
    within_tol_items = [
        r.within_tolerance for r in evaluated if r.within_tolerance is not None
    ]
    exact_items = [r.exact_match for r in evaluated if r.exact_match is not None]
    dir_items = [
        r.directional_correct for r in evaluated if r.directional_correct is not None
    ]
    correct_items = [r.correct for r in evaluated if r.correct is not None]

    mae = sum(abs_errors) / len(abs_errors) if abs_errors else None
    rmse = (
        math.sqrt(sum(err * err for err in abs_errors) / len(abs_errors))
        if abs_errors
        else None
    )
    mean_signed = sum(signed_errors) / len(signed_errors) if signed_errors else None
    within_tol_rate = (
        sum(1 for flag in within_tol_items if flag) / len(within_tol_items)
        if within_tol_items
        else None
    )
    exact_rate = (
        sum(1 for flag in exact_items if flag) / len(exact_items)
        if exact_items
        else None
    )
    dir_acc = (
        sum(1 for flag in dir_items if flag) / len(dir_items) if dir_items else None
    )
    acc = (
        sum(1 for flag in correct_items if flag) / len(correct_items)
        if correct_items
        else None
    )

    return {
        "expected_count": expected_count,
        "total_records": len(records),
        "evaluated_count": len(evaluated),
        "pending_count": len(pending),
        "missing_count": len(missing),
        "abstained_count": len(abstained),
        "invalid_count": len(invalid),
        "duplicate_count": len(duplicate),
        "unresolved_count": len(unresolved),
        "invalidated_count": len(invalidated),
        "coverage": coverage,
        "abstention_rate": abstention_rate,
        "missing_rate": missing_rate,
        "mae": mae,
        "rmse": rmse,
        "mean_signed_error": mean_signed,
        "within_tolerance_rate": within_tol_rate,
        "exact_match_rate": exact_rate,
        "directional_accuracy": dir_acc,
        "accuracy": acc,
        "calibration_bins": _compute_calibration_bins(records),
    }


def _compute_baseline_slice(
    model_records: Sequence[PredictionRecord],
    baseline_records: Sequence[BaselinePredictionRecord],
) -> dict[str, object]:
    """Compute baseline performance and matched-pair relative improvement."""
    evaluated = [r for r in baseline_records if r.status == "evaluated"]
    unavailable = [r for r in baseline_records if r.status == "unavailable"]
    available = [r for r in baseline_records if r.status != "unavailable"]

    abs_errors = [r.error for r in evaluated if r.error is not None]
    signed_errors = [r.signed_error for r in evaluated if r.signed_error is not None]
    within_items = [
        r.within_tolerance for r in evaluated if r.within_tolerance is not None
    ]
    exact_items = [r.exact_match for r in evaluated if r.exact_match is not None]
    dir_items = [
        r.directional_correct for r in evaluated if r.directional_correct is not None
    ]
    correct_items = [r.correct for r in evaluated if r.correct is not None]

    mae = sum(abs_errors) / len(abs_errors) if abs_errors else None
    rmse = (
        math.sqrt(sum(e * e for e in abs_errors) / len(abs_errors))
        if abs_errors
        else None
    )
    mean_signed = sum(signed_errors) / len(signed_errors) if signed_errors else None
    within_tol_rate = (
        sum(1 for f in within_items if f) / len(within_items) if within_items else None
    )
    exact_rate = (
        sum(1 for f in exact_items if f) / len(exact_items) if exact_items else None
    )
    dir_acc = sum(1 for f in dir_items if f) / len(dir_items) if dir_items else None
    acc = (
        sum(1 for f in correct_items if f) / len(correct_items)
        if correct_items
        else None
    )

    model_by_slot = {
        (r.created_tick, r.target_tick): r
        for r in model_records
        if r.status == "evaluated"
    }
    base_by_slot = {(r.created_tick, r.target_tick): r for r in evaluated}
    common_slots = sorted(set(model_by_slot.keys()) & set(base_by_slot.keys()))
    matched_model_errs = [
        model_by_slot[slot].error
        for slot in common_slots
        if model_by_slot[slot].error is not None
        and base_by_slot[slot].error is not None
    ]
    matched_base_errs = [
        base_by_slot[slot].error
        for slot in common_slots
        if model_by_slot[slot].error is not None
        and base_by_slot[slot].error is not None
    ]
    matched_model_ok = [
        model_by_slot[slot].correct
        for slot in common_slots
        if model_by_slot[slot].correct is not None
        and base_by_slot[slot].correct is not None
    ]
    matched_base_ok = [
        base_by_slot[slot].correct
        for slot in common_slots
        if model_by_slot[slot].correct is not None
        and base_by_slot[slot].correct is not None
    ]

    rel_mae_improvement: float | None = None
    if matched_model_errs and matched_base_errs:
        base_mean = sum(e for e in matched_base_errs if e is not None) / len(
            matched_base_errs
        )
        model_mean = sum(e for e in matched_model_errs if e is not None) / len(
            matched_model_errs
        )
        if base_mean > 0.0:
            rel_mae_improvement = (base_mean - model_mean) / base_mean

    acc_delta: float | None = None
    if matched_model_ok and matched_base_ok:
        m_acc = sum(1 for flag in matched_model_ok if flag) / len(matched_model_ok)
        b_acc = sum(1 for flag in matched_base_ok if flag) / len(matched_base_ok)
        acc_delta = m_acc - b_acc

    return {
        "total_records": len(baseline_records),
        "available_count": len(available),
        "unavailable_count": len(unavailable),
        "evaluated_count": len(evaluated),
        "mae": mae,
        "rmse": rmse,
        "mean_signed_error": mean_signed,
        "within_tolerance_rate": within_tol_rate,
        "exact_match_rate": exact_rate,
        "directional_accuracy": dir_acc,
        "accuracy": acc,
        "matched_pair_count": len(common_slots),
        "relative_mae_improvement": rel_mae_improvement,
        "accuracy_delta": acc_delta,
    }


def _spec_matches_target(spec: PredictionSpec, target: EvaluationTarget) -> bool:
    """Return True if a PredictionSpec addresses target by id or tuple."""
    if spec.target_id is not None:
        return spec.target_id == target.target_id
    return (
        spec.component_id == target.component_id
        and spec.property_name == target.property_name
        and spec.kind == target.kind
        and spec.horizon_ticks == target.horizon_ticks
    )


def _describe_target_mismatch(
    spec: PredictionSpec,
    target: EvaluationTarget,
) -> str | None:
    """Describe field mismatches when a spec explicitly references target_id."""
    mismatches: list[str] = []
    if spec.component_id != target.component_id:
        mismatches.append(
            f"component_id {spec.component_id!r} != {target.component_id!r}"
        )
    if spec.property_name != target.property_name:
        mismatches.append(
            f"property_name {spec.property_name!r} != {target.property_name!r}"
        )
    if spec.kind != target.kind:
        mismatches.append(f"kind {spec.kind!r} != {target.kind!r}")
    if spec.horizon_ticks != target.horizon_ticks:
        mismatches.append(
            f"horizon_ticks {spec.horizon_ticks} != {target.horizon_ticks}"
        )
    if not mismatches:
        return None
    return f"Target {target.target_id!r} mismatch: " + "; ".join(mismatches)


class PredictionTracker:
    """Records predictions prior to outcome and evaluates them deterministically."""

    def __init__(
        self,
        records: list[PredictionRecord] | None = None,
        *,
        baseline_records: list[BaselinePredictionRecord] | None = None,
    ) -> None:
        """Initialize prediction tracker from optional saved records."""
        self._records: list[PredictionRecord] = (
            list(records) if records is not None else []
        )
        self._baseline_records: list[BaselinePredictionRecord] = (
            list(baseline_records) if baseline_records is not None else []
        )

    @property
    def records(self) -> tuple[PredictionRecord, ...]:
        """Return all tracked participant prediction records."""
        return tuple(self._records)

    @property
    def baseline_records(self) -> tuple[BaselinePredictionRecord, ...]:
        """Return all tracked deterministic baseline prediction records."""
        return tuple(self._baseline_records)

    def record_prediction(
        self,
        *,
        observation: Observation,
        spec: PredictionSpec,
        action_summary: str | None,
        unit: str = "",
        tolerance: float | None = None,
        mandatory: bool = False,
    ) -> PredictionRecord:
        """Record a single prediction before the target tick occurs."""
        baseline = lookup_observable_value(
            observation,
            spec.component_id,
            spec.property_name,
        )
        status: PredictionStatus = "abstained" if spec.abstain else "pending"
        record = PredictionRecord(
            prediction_id=str(uuid4()),
            created_tick=observation.tick,
            target_tick=observation.tick + spec.horizon_ticks,
            observation_id=observation.observation_id,
            action_summary=action_summary,
            spec=spec,
            unit=unit,
            tolerance=tolerance,
            mandatory=mandatory,
            status=status,
            baseline_value=baseline,
        )
        self._records.append(record)
        return record

    def record_turn_predictions(
        self,
        *,
        observation: Observation,
        submitted_specs: Sequence[PredictionSpec] | None,
        targets: Sequence[EvaluationTarget],
        action_summary: str | None,
        max_ticks: int | None,
        baseline_predictor: BaselinePredictor,
    ) -> tuple[tuple[PredictionRecord, ...], tuple[BaselinePredictionRecord, ...]]:
        """Validate targets, record participant predictions, and generate baselines."""
        applicable_targets = [
            target
            for target in targets
            if max_ticks is None
            or (observation.tick + target.horizon_ticks) <= max_ticks
        ]
        target_by_id = {target.target_id: target for target in targets}

        new_baselines: list[BaselinePredictionRecord] = []
        for target in applicable_targets:
            pers, linear = baseline_predictor.generate_for_target(target, observation)
            self._baseline_records.extend((pers, linear))
            new_baselines.extend((pers, linear))

        specs = list(submitted_specs) if submitted_specs is not None else []
        matched_indices: set[int] = set()
        new_records: list[PredictionRecord] = []

        # Flag explicit unknown target identifiers immediately when targets are defined.
        if targets:
            for idx, spec in enumerate(specs):
                if spec.target_id is not None and spec.target_id not in target_by_id:
                    matched_indices.add(idx)
                    baseline_val = lookup_observable_value(
                        observation,
                        spec.component_id,
                        spec.property_name,
                    )
                    rec = PredictionRecord(
                        prediction_id=str(uuid4()),
                        created_tick=observation.tick,
                        target_tick=observation.tick + spec.horizon_ticks,
                        observation_id=observation.observation_id,
                        action_summary=action_summary,
                        spec=spec,
                        status="invalid",
                        validation_error=f"Unknown target_id {spec.target_id!r}.",
                        baseline_value=baseline_val,
                    )
                    self._records.append(rec)
                    new_records.append(rec)

        for target in applicable_targets:
            matches = [
                (idx, spec)
                for idx, spec in enumerate(specs)
                if idx not in matched_indices and _spec_matches_target(spec, target)
            ]
            baseline_val = lookup_observable_value(
                observation,
                target.component_id,
                target.property_name,
            )

            if not matches:
                if target.mandatory:
                    placeholder = PredictionSpec(
                        component_id=target.component_id,
                        property_name=target.property_name,
                        kind=target.kind,
                        expected_value=None,
                        horizon_ticks=target.horizon_ticks,
                        target_id=target.target_id,
                        abstain=True,
                    )
                    missing_rec = PredictionRecord(
                        prediction_id=str(uuid4()),
                        created_tick=observation.tick,
                        target_tick=observation.tick + target.horizon_ticks,
                        observation_id=observation.observation_id,
                        action_summary=action_summary,
                        spec=placeholder,
                        unit=target.unit,
                        tolerance=target.tolerance,
                        mandatory=True,
                        status="missing",
                        validation_error=(
                            f"Missing mandatory prediction for {target.target_id!r}."
                        ),
                        baseline_value=baseline_val,
                    )
                    self._records.append(missing_rec)
                    new_records.append(missing_rec)
                continue

            if len(matches) > 1:
                for idx, dup_spec in matches:
                    matched_indices.add(idx)
                    dup_rec = PredictionRecord(
                        prediction_id=str(uuid4()),
                        created_tick=observation.tick,
                        target_tick=observation.tick + dup_spec.horizon_ticks,
                        observation_id=observation.observation_id,
                        action_summary=action_summary,
                        spec=dup_spec,
                        unit=target.unit,
                        tolerance=target.tolerance,
                        mandatory=target.mandatory,
                        status="duplicate",
                        validation_error=(
                            f"Duplicate prediction for target {target.target_id!r}."
                        ),
                        baseline_value=baseline_val,
                    )
                    self._records.append(dup_rec)
                    new_records.append(dup_rec)
                continue

            idx, chosen = matches[0]
            matched_indices.add(idx)
            mismatch_err = _describe_target_mismatch(chosen, target)
            normalized_spec = chosen.model_copy(update={"target_id": target.target_id})
            if mismatch_err is not None:
                rec_status: PredictionStatus = "invalid"
            elif chosen.abstain:
                rec_status = "abstained"
            else:
                rec_status = "pending"

            rec = PredictionRecord(
                prediction_id=str(uuid4()),
                created_tick=observation.tick,
                target_tick=observation.tick + chosen.horizon_ticks,
                observation_id=observation.observation_id,
                action_summary=action_summary,
                spec=normalized_spec,
                unit=target.unit,
                tolerance=target.tolerance,
                mandatory=target.mandatory,
                status=rec_status,
                validation_error=mismatch_err,
                baseline_value=baseline_val,
            )
            self._records.append(rec)
            new_records.append(rec)

        # Record any remaining non-target predictions submitted by the participant.
        for idx, extra_spec in enumerate(specs):
            if idx in matched_indices:
                continue
            extra_rec = self.record_prediction(
                observation=observation,
                spec=extra_spec,
                action_summary=action_summary,
            )
            new_records.append(extra_rec)

        return tuple(new_records), tuple(new_baselines)

    def evaluate_due(self, observation: Observation) -> tuple[PredictionRecord, ...]:
        """Evaluate all pending predictions whose target_tick matches observation."""
        evaluated: list[PredictionRecord] = []
        for idx, rec in enumerate(self._records):
            if rec.status != "pending" or rec.target_tick != observation.tick:
                continue
            actual = lookup_observable_value(
                observation,
                rec.spec.component_id,
                rec.spec.property_name,
            )
            updates = _compute_score_fields(
                kind=rec.spec.kind,
                expected=rec.spec.expected_value,
                baseline=rec.baseline_value,
                actual=actual,
                tolerance=rec.tolerance,
                evaluated_tick=observation.tick,
            )
            updated = rec.model_copy(update=updates)
            self._records[idx] = updated
            evaluated.append(updated)
        return tuple(evaluated)

    def evaluate_due_baselines(
        self,
        observation: Observation,
    ) -> tuple[BaselinePredictionRecord, ...]:
        """Evaluate pending baseline predictions against observation at target_tick."""
        evaluated: list[BaselinePredictionRecord] = []
        for idx, rec in enumerate(self._baseline_records):
            if rec.status != "pending" or rec.target_tick != observation.tick:
                continue
            actual = lookup_observable_value(
                observation,
                rec.component_id,
                rec.property_name,
            )
            updates = _compute_score_fields(
                kind=rec.kind,
                expected=rec.expected_value,
                baseline=rec.baseline_value,
                actual=actual,
                tolerance=rec.tolerance,
                evaluated_tick=observation.tick,
            )
            updated = rec.model_copy(update=updates)
            self._baseline_records[idx] = updated
            evaluated.append(updated)
        return tuple(evaluated)

    def finalize_unresolved(self) -> tuple[PredictionRecord, ...]:
        """Mark remaining pending predictions as unresolved when run terminates."""
        changed: list[PredictionRecord] = []
        for idx, rec in enumerate(self._records):
            if rec.status == "pending":
                updated = rec.model_copy(update={"status": "unresolved"})
                self._records[idx] = updated
                changed.append(updated)
        for idx, b_rec in enumerate(self._baseline_records):
            if b_rec.status == "pending":
                self._baseline_records[idx] = b_rec.model_copy(
                    update={"status": "unresolved"}
                )
        return tuple(changed)

    def invalidate_pending(self) -> tuple[PredictionRecord, ...]:
        """Mark pending predictions as invalidated when state is reset."""
        changed: list[PredictionRecord] = []
        for idx, rec in enumerate(self._records):
            if rec.status == "pending":
                updated = rec.model_copy(update={"status": "invalidated"})
                self._records[idx] = updated
                changed.append(updated)
        for idx, b_rec in enumerate(self._baseline_records):
            if b_rec.status == "pending":
                self._baseline_records[idx] = b_rec.model_copy(
                    update={"status": "invalidated"}
                )
        return tuple(changed)

    def summary(
        self,
        *,
        first_intervention_tick: int | None = None,
    ) -> dict[str, object]:
        """Compute per-quantity, baseline-compared, and overall prediction metrics."""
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

        distinct_num_quantities = {
            (r.spec.component_id, r.spec.property_name, r.unit) for r in numerical
        }
        mixed_units = len(distinct_num_quantities) > 1
        mae: float | None = (
            sum(r.error for r in numerical if r.error is not None) / len(numerical)
            if numerical and not mixed_units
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

        overall_slice = _compute_slice_metrics(self._records)
        by_target = self._build_target_groups(first_intervention_tick)

        return {
            "total": len(self._records),
            "evaluated": len(evaluated),
            "pending": sum(1 for r in self._records if r.status == "pending"),
            "unresolved": sum(1 for r in self._records if r.status == "unresolved"),
            "invalidated": sum(1 for r in self._records if r.status == "invalidated"),
            "missing": overall_slice["missing_count"],
            "abstained": overall_slice["abstained_count"],
            "invalid": overall_slice["invalid_count"],
            "duplicate": overall_slice["duplicate_count"],
            "expected_count": overall_slice["expected_count"],
            "coverage": overall_slice["coverage"],
            "abstention_rate": overall_slice["abstention_rate"],
            "mean_absolute_error": mae,
            "mae_suppressed_mixed_units": mixed_units,
            "directional_accuracy": dir_acc,
            "categorical_accuracy": cat_acc,
            "within_tolerance_rate": overall_slice["within_tolerance_rate"],
            "exact_match_rate": overall_slice["exact_match_rate"],
            "before_intervention_accuracy": before_acc,
            "after_intervention_accuracy": after_acc,
            "calibration_bins": _compute_calibration_bins(self._records),
            "by_target": by_target,
        }

    def _build_target_groups(
        self,
        first_intervention_tick: int | None,
    ) -> list[dict[str, object]]:
        """Group metrics and baseline comparisons independently per physical target."""
        grouped_model: dict[tuple[str, str, str, str, int], list[PredictionRecord]] = {}
        target_ids_by_key: dict[tuple[str, str, str, str, int], str | None] = {}

        for rec in self._records:
            key = (
                rec.spec.component_id,
                rec.spec.property_name,
                rec.unit,
                rec.spec.kind,
                rec.spec.horizon_ticks,
            )
            grouped_model.setdefault(key, []).append(rec)
            if rec.spec.target_id and key not in target_ids_by_key:
                target_ids_by_key[key] = rec.spec.target_id

        grouped_base: dict[
            tuple[str, str, str, str, int],
            dict[BaselineName, list[BaselinePredictionRecord]],
        ] = {}
        for b_rec in self._baseline_records:
            key = (
                b_rec.component_id,
                b_rec.property_name,
                b_rec.unit,
                b_rec.kind,
                b_rec.horizon_ticks,
            )
            grouped_model.setdefault(key, [])
            if b_rec.target_id and key not in target_ids_by_key:
                target_ids_by_key[key] = b_rec.target_id
            by_name = grouped_base.setdefault(key, {})
            by_name.setdefault(b_rec.baseline_name, []).append(b_rec)

        result: list[dict[str, object]] = []
        for key in sorted(grouped_model.keys()):
            comp_id, prop_name, unit, kind, horizon = key
            m_recs = grouped_model[key]
            b_map = grouped_base.get(key, {})
            pers_recs = b_map.get("persistence", [])
            lin_recs = b_map.get("linear_extrapolation", [])

            entry: dict[str, object] = {
                "target_id": target_ids_by_key.get(key),
                "component_id": comp_id,
                "property_name": prop_name,
                "unit": unit,
                "kind": kind,
                "horizon_ticks": horizon,
                "model": _compute_slice_metrics(m_recs),
                "baselines": {
                    "persistence": _compute_baseline_slice(m_recs, pers_recs),
                    "linear_extrapolation": _compute_baseline_slice(m_recs, lin_recs),
                },
            }

            if first_intervention_tick is not None:
                m_before = [
                    r for r in m_recs if r.created_tick < first_intervention_tick
                ]
                m_after = [
                    r for r in m_recs if r.created_tick >= first_intervention_tick
                ]
                p_before = [
                    r for r in pers_recs if r.created_tick < first_intervention_tick
                ]
                p_after = [
                    r for r in pers_recs if r.created_tick >= first_intervention_tick
                ]
                l_before = [
                    r for r in lin_recs if r.created_tick < first_intervention_tick
                ]
                l_after = [
                    r for r in lin_recs if r.created_tick >= first_intervention_tick
                ]
                entry["before_intervention"] = {
                    "model": _compute_slice_metrics(m_before),
                    "baselines": {
                        "persistence": _compute_baseline_slice(m_before, p_before),
                        "linear_extrapolation": _compute_baseline_slice(
                            m_before, l_before
                        ),
                    },
                }
                entry["after_intervention"] = {
                    "model": _compute_slice_metrics(m_after),
                    "baselines": {
                        "persistence": _compute_baseline_slice(m_after, p_after),
                        "linear_extrapolation": _compute_baseline_slice(
                            m_after, l_after
                        ),
                    },
                }

            result.append(entry)
        return result
