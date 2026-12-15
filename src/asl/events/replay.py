"""Recorded experiment playback without invoking language model inference."""

from typing import Any

from pydantic import BaseModel, ConfigDict

from asl.events.manifest import ExperimentManifest
from asl.events.schema import ExperimentEvent, ExperimentEventType
from asl.events.store import ExperimentStore


class PlaybackFrame(BaseModel):
    """Reconstructed state and cognition snapshot at one recorded event."""

    model_config = ConfigDict(frozen=True)

    sequence_number: int
    tick: int | None
    timestamp_utc: str
    event_type: ExperimentEventType
    spacecraft_state: dict[str, Any] | None = None
    observation: dict[str, Any] | None = None
    model_response: dict[str, Any] | None = None
    hypotheses: list[str] = []
    predictions: list[dict[str, Any]] = []
    decision: dict[str, Any] | None = None
    action: dict[str, Any] | None = None
    intervention: dict[str, Any] | None = None
    journal_entries: list[dict[str, Any]] = []


class RecordedPlayback(BaseModel):
    """Complete reconstructed timeline of a recorded experiment."""

    model_config = ConfigDict(frozen=True)

    mode: str = "recorded_playback"
    manifest: ExperimentManifest
    frames: tuple[PlaybackFrame, ...]
    events: tuple[ExperimentEvent, ...]


class ExperimentPlayback:
    """Reconstruct recorded experiment runs strictly from persisted events."""

    def __init__(self, store: ExperimentStore) -> None:
        """Bind playback reader to an ExperimentStore."""
        self._store = store

    def reconstruct(self, run_id: str) -> RecordedPlayback:
        """Reconstruct recorded frames without re-running model inference."""
        manifest = self._store.get_manifest(run_id)
        if manifest is None:
            raise KeyError(f"Unknown experiment run_id {run_id!r}.")
        events = self._store.get_events(run_id)

        current_state: dict[str, Any] | None = None
        current_obs: dict[str, Any] | None = None
        current_response: dict[str, Any] | None = None
        current_hypotheses: list[str] = []
        current_predictions: list[dict[str, Any]] = []
        current_decision: dict[str, Any] | None = None
        current_action: dict[str, Any] | None = None
        current_intervention: dict[str, Any] | None = None
        current_journal_entries: list[dict[str, Any]] = []

        frames: list[PlaybackFrame] = []
        for event in events:
            payload = event.payload
            etype = event.event_type
            if etype is ExperimentEventType.SIMULATION_STATE_UPDATED:
                current_state = payload
            elif etype in (
                ExperimentEventType.OBSERVATION_CREATED,
                ExperimentEventType.OBSERVATION_DELIVERED,
            ):
                current_obs = payload.get("observation", payload)
            elif etype is ExperimentEventType.INFERENCE_COMPLETED:
                current_response = payload
            elif etype is ExperimentEventType.PARTICIPANT_HYPOTHESIS:
                hyp = payload.get("hypotheses")
                if isinstance(hyp, list):
                    current_hypotheses = [str(item) for item in hyp]
            elif etype is ExperimentEventType.PARTICIPANT_PREDICTION:
                pred = payload.get("prediction")
                if isinstance(pred, dict):
                    current_predictions = [*current_predictions, pred]
            elif etype is ExperimentEventType.BRANCH_CREATED:
                inherited = payload.get("inherited_journal_entries")
                if isinstance(inherited, list):
                    current_journal_entries = [
                        dict(item) for item in inherited if isinstance(item, dict)
                    ]
            elif etype is ExperimentEventType.PARTICIPANT_JOURNAL_ENTRY:
                current_journal_entries = [*current_journal_entries, dict(payload)]
            elif etype is ExperimentEventType.PARTICIPANT_DECISION:
                current_decision = payload
            elif etype in (
                ExperimentEventType.ACTION_EXECUTED,
                ExperimentEventType.ACTION_REJECTED,
            ):
                current_action = payload
            elif etype is ExperimentEventType.RESEARCHER_INTERVENTION:
                current_intervention = payload

            frames.append(
                PlaybackFrame(
                    sequence_number=event.sequence_number,
                    tick=event.tick,
                    timestamp_utc=event.timestamp_utc,
                    event_type=etype,
                    spacecraft_state=current_state,
                    observation=current_obs,
                    model_response=current_response,
                    hypotheses=list(current_hypotheses),
                    predictions=list(current_predictions),
                    decision=current_decision,
                    action=current_action,
                    intervention=current_intervention,
                    journal_entries=list(current_journal_entries),
                )
            )

        return RecordedPlayback(
            manifest=manifest,
            frames=tuple(frames),
            events=events,
        )
