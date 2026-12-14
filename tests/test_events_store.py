"""Tests for structured event schemas, SQLite persistence, export, and playback."""

import json
import sqlite3
from pathlib import Path
from uuid import uuid4

import pytest

from asl.engine import Action, SimulationEngine
from asl.events import (
    EVENT_SCHEMA_VERSION,
    EventSource,
    EventVisibility,
    ExperimentEvent,
    ExperimentEventType,
    ExperimentManifest,
    ExperimentPlayback,
    ExperimentStore,
    compute_manual_hash,
    deserialize_checkpoint,
    get_git_commit,
    serialize_checkpoint,
)
from asl.scenarios.human import (
    SCENARIO_ID,
    SCENARIO_VERSION,
    build_odyssey_scenario,
    reduced_solar_generation,
)


def test_store_manifest_events_filtering_and_secret_sanitization(
    tmp_path: Path,
) -> None:
    """Verify SQLite persistence, filtering, ordering, and secret stripping."""
    db_path = tmp_path / "asl.db"
    store = ExperimentStore(db_path)
    run_id = str(uuid4())
    scenario = build_odyssey_scenario()

    manifest = ExperimentManifest(
        run_id=run_id,
        protocol_id="odyssey_cognitive_v1",
        protocol_version="1.0.0",
        scenario_id=SCENARIO_ID,
        scenario_version=SCENARIO_VERSION,
        scenario_compatibility_id=scenario.compatibility_id,
        asl_git_commit=get_git_commit(),
        simulation_seed=7,
        inference_seed=None,
        model_id="gemma-4-e2b",
        backend_name="openai_compatible",
        backend_version="1.0.0",
        backend_endpoint="http://127.0.0.1:8080/v1",
        operating_manual_version="1.1.0",
        operating_manual_hash=compute_manual_hash(),
        sampling={"temperature": 0.2, "api_key": "should-never-persist"},
    )
    store.create_experiment(manifest)
    loaded = store.get_manifest(run_id)
    assert loaded is not None
    assert "api_key" not in loaded.sampling
    assert loaded.inference_seed is None

    events = [
        ExperimentEvent(
            run_id=run_id,
            sequence_number=0,
            tick=0,
            event_type=ExperimentEventType.EXPERIMENT_CREATED,
            source=EventSource.RUNNER,
            visibility=EventVisibility.SYSTEM,
            payload={"authorization": "Bearer secret", "note": "created"},
        ),
        ExperimentEvent(
            run_id=run_id,
            sequence_number=1,
            tick=0,
            event_type=ExperimentEventType.OBSERVATION_DELIVERED,
            source=EventSource.ENGINE,
            visibility=EventVisibility.PARTICIPANT,
            correlation_id="cycle-0",
            payload={"observation": {"tick": 0}},
        ),
        ExperimentEvent(
            run_id=run_id,
            sequence_number=2,
            tick=1,
            event_type=ExperimentEventType.EQUIPMENT_FAILURE,
            source=EventSource.ENGINE,
            visibility=EventVisibility.RESEARCHER,
            component_id="coolant_pump",
            correlation_id="cycle-1",
            payload={"component_id": "coolant_pump", "operating_state": "faulted"},
        ),
    ]
    for ev in events:
        store.append_event(ev)

    # Duplicate sequence numbers for the same run_id are rejected.
    with pytest.raises(sqlite3.IntegrityError):
        store.append_event(events[0])

    all_events = store.get_events(run_id)
    assert [ev.sequence_number for ev in all_events] == [0, 1, 2]
    assert all_events[0].schema_version == EVENT_SCHEMA_VERSION
    assert "authorization" not in all_events[0].payload
    assert all_events[0].payload["note"] == "created"

    assert len(store.get_events(run_id, after_seq=0)) == 2
    assert len(store.get_events(run_id, component_id="coolant_pump")) == 1
    assert (
        store.get_events(
            run_id,
            visibility=EventVisibility.PARTICIPANT.value,
        )[0].event_type
        is ExperimentEventType.OBSERVATION_DELIVERED
    )

    # Export manifest.json and events.jsonl cleanly.
    export_dir = tmp_path / "exports"
    manifest_path, events_path = store.export_experiment(run_id, export_dir)
    assert manifest_path.exists()
    assert events_path.exists()
    lines = events_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3
    assert "should-never-persist" not in manifest_path.read_text(encoding="utf-8")
    assert "Bearer secret" not in events_path.read_text(encoding="utf-8")
    assert json.loads(lines[2])["component_id"] == "coolant_pump"
    store.close()


def test_checkpoint_json_roundtrip_and_recorded_playback(tmp_path: Path) -> None:
    """Verify JSON checkpoint persistence and recorded playback without inference."""
    scenario = build_odyssey_scenario()
    run_id = str(uuid4())
    engine = SimulationEngine(scenario, seed=19, run_id=run_id)
    engine.schedule_intervention(reduced_solar_generation(2, illumination=0.4))
    engine.act(Action("o2_generator", "set_output", {"output_setting": 0.7}))
    engine.step()
    cp = engine.checkpoint()

    encoded = serialize_checkpoint(cp)
    decoded = deserialize_checkpoint(json.loads(json.dumps(encoded)))
    assert decoded == cp

    restored = SimulationEngine(scenario, seed=0)
    restored.restore(decoded)
    engine.step()
    restored.step()
    assert restored.ground_truth_state() == engine.ground_truth_state()

    # Store checkpoint and reconstruct recorded playback without model calls.
    store = ExperimentStore(tmp_path / "playback.db")
    store.create_experiment(
        ExperimentManifest(
            run_id=run_id,
            protocol_id="odyssey_cognitive_v1",
            protocol_version="1.0.0",
            scenario_id=SCENARIO_ID,
            scenario_version=SCENARIO_VERSION,
            scenario_compatibility_id=scenario.compatibility_id,
            simulation_seed=19,
            backend_name="scripted",
            backend_version="1.0.0",
        )
    )
    cp_meta = store.save_checkpoint(
        "cp-1",
        cp,
        label="before_solar_drop",
        runner_state={"tick": 1, "api_key": "stripped"},
    )
    assert cp_meta["tick"] == 1
    loaded_cp = store.get_checkpoint("cp-1")
    assert loaded_cp is not None
    assert loaded_cp[0] == cp
    assert "api_key" not in loaded_cp[1]

    store.append_event(
        ExperimentEvent(
            run_id=run_id,
            sequence_number=0,
            tick=0,
            event_type=ExperimentEventType.OBSERVATION_DELIVERED,
            source=EventSource.ENGINE,
            visibility=EventVisibility.PARTICIPANT,
            payload={"observation": {"tick": 0}},
        )
    )
    store.append_event(
        ExperimentEvent(
            run_id=run_id,
            sequence_number=1,
            tick=0,
            event_type=ExperimentEventType.INFERENCE_COMPLETED,
            source=EventSource.INFERENCE,
            visibility=EventVisibility.RESEARCHER,
            payload={"raw_text": '{"abstain": true}'},
        )
    )
    store.append_event(
        ExperimentEvent(
            run_id=run_id,
            sequence_number=2,
            tick=1,
            event_type=ExperimentEventType.SIMULATION_STATE_UPDATED,
            source=EventSource.ENGINE,
            visibility=EventVisibility.RESEARCHER,
            payload={"tick": 1},
        )
    )

    playback = ExperimentPlayback(store).reconstruct(run_id)
    assert playback.mode == "recorded_playback"
    assert len(playback.frames) == 3
    assert playback.frames[2].spacecraft_state == {"tick": 1}
    assert playback.frames[2].model_response == {"raw_text": '{"abstain": true}'}
    store.close()
