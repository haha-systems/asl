"""SQLite persistence, structured checkpoint serialization, and JSONL export."""

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from asl.engine import (
    Action,
    ActionRecord,
    AddComponentPropertyDelta,
    AddInternalStateDelta,
    AddResourceDelta,
    ComponentObservation,
    ComponentState,
    Connection,
    EventType,
    ExperienceOperation,
    ExperienceOperationType,
    Observation,
    PropertyValue,
    ScheduledIntervention,
    SetComponentProperty,
    SetInternalState,
    SetOperatingState,
    SetResourceQuantity,
    SimulationCheckpoint,
    SimulationEvent,
    StateChange,
    StateSnapshot,
)
from asl.events.manifest import ExperimentManifest, sanitize_mapping
from asl.events.schema import EventSource, EventVisibility, ExperimentEvent, utc_now_iso


def _serialize_state_change(change: StateChange) -> dict[str, Any]:
    """Serialize one engine StateChange into a JSON-compatible dictionary."""
    match change:
        case SetComponentProperty(component_id=cid, property_name=pname, value=val):
            return {
                "kind": "SetComponentProperty",
                "component_id": cid,
                "property_name": pname,
                "value": val,
            }
        case AddComponentPropertyDelta(
            component_id=cid, property_name=pname, delta=delta
        ):
            return {
                "kind": "AddComponentPropertyDelta",
                "component_id": cid,
                "property_name": pname,
                "delta": delta,
            }
        case SetInternalState(component_id=cid, key=key, value=val):
            return {
                "kind": "SetInternalState",
                "component_id": cid,
                "key": key,
                "value": val,
            }
        case AddInternalStateDelta(component_id=cid, key=key, delta=delta):
            return {
                "kind": "AddInternalStateDelta",
                "component_id": cid,
                "key": key,
                "delta": delta,
            }
        case SetOperatingState(component_id=cid, operating_state=op_state):
            return {
                "kind": "SetOperatingState",
                "component_id": cid,
                "operating_state": op_state,
            }
        case AddResourceDelta(resource_id=rid, delta=delta):
            return {
                "kind": "AddResourceDelta",
                "resource_id": rid,
                "delta": delta,
            }
        case SetResourceQuantity(resource_id=rid, quantity=qty):
            return {
                "kind": "SetResourceQuantity",
                "resource_id": rid,
                "quantity": qty,
            }


def _deserialize_state_change(data: dict[str, Any]) -> StateChange:
    """Reconstruct a StateChange instance from serialized JSON data."""
    kind = data["kind"]
    if kind == "SetComponentProperty":
        return SetComponentProperty(
            data["component_id"],
            data["property_name"],
            data["value"],
        )
    if kind == "AddComponentPropertyDelta":
        return AddComponentPropertyDelta(
            data["component_id"],
            data["property_name"],
            data["delta"],
        )
    if kind == "SetInternalState":
        return SetInternalState(data["component_id"], data["key"], data["value"])
    if kind == "AddInternalStateDelta":
        return AddInternalStateDelta(
            data["component_id"],
            data["key"],
            data["delta"],
        )
    if kind == "SetOperatingState":
        return SetOperatingState(data["component_id"], data["operating_state"])
    if kind == "AddResourceDelta":
        return AddResourceDelta(data["resource_id"], data["delta"])
    if kind == "SetResourceQuantity":
        return SetResourceQuantity(data["resource_id"], data["quantity"])
    raise ValueError(f"Unsupported StateChange kind {kind!r}.")


def serialize_intervention(intervention: ScheduledIntervention) -> dict[str, Any]:
    """Serialize a ScheduledIntervention to a JSON-compatible dictionary."""
    return {
        "intervention_id": intervention.intervention_id,
        "tick": intervention.tick,
        "priority": intervention.priority,
        "changes": [_serialize_state_change(c) for c in intervention.changes],
        "metadata": dict(intervention.metadata),
    }


def deserialize_intervention(data: dict[str, Any]) -> ScheduledIntervention:
    """Deserialize a ScheduledIntervention from JSON data."""
    return ScheduledIntervention(
        intervention_id=data["intervention_id"],
        tick=int(data["tick"]),
        priority=int(data["priority"]),
        changes=tuple(_deserialize_state_change(c) for c in data["changes"]),
        metadata=dict(data.get("metadata", {})),
    )


def _serialize_observation(obs: Observation) -> dict[str, Any]:
    """Serialize an engine Observation into JSON-compatible structure."""
    return {
        "tick": obs.tick,
        "elapsed_time": obs.elapsed_time,
        "observation_id": obs.observation_id,
        "resources": dict(obs.resources),
        "components": {
            key: {
                "component_id": comp.component_id,
                "component_type": comp.component_type,
                "operating_state": comp.operating_state,
                "properties": dict(comp.properties),
                "supported_actions": list(comp.supported_actions),
            }
            for key, comp in obs.components.items()
        },
    }


def _deserialize_observation(data: dict[str, Any]) -> Observation:
    """Deserialize an engine Observation from JSON data."""
    components: dict[str, ComponentObservation] = {}
    for key, raw_comp in data["components"].items():
        components[key] = ComponentObservation(
            component_id=raw_comp["component_id"],
            component_type=raw_comp["component_type"],
            operating_state=raw_comp["operating_state"],
            properties=dict(raw_comp["properties"]),
            supported_actions=tuple(raw_comp["supported_actions"]),
        )
    return Observation(
        tick=int(data["tick"]),
        elapsed_time=float(data["elapsed_time"]),
        components=components,
        resources={k: float(v) for k, v in data["resources"].items()},
        observation_id=str(data["observation_id"]),
    )


def _serialize_action(action: Action) -> dict[str, Any]:
    """Serialize an Action into JSON data."""
    return {
        "component_id": action.component_id,
        "action_name": action.action_name,
        "parameters": dict(action.parameters),
    }


def _deserialize_action(data: dict[str, Any]) -> Action:
    """Deserialize an Action from JSON data."""
    return Action(
        component_id=data["component_id"],
        action_name=data["action_name"],
        parameters=dict(data.get("parameters", {})),
    )


def serialize_checkpoint(checkpoint: SimulationCheckpoint) -> dict[str, Any]:
    """Serialize a SimulationCheckpoint to pure JSON without pickle."""
    rng_version = checkpoint.rng_state[0]
    rng_mt_state = checkpoint.rng_state[1]
    rng_gauss = checkpoint.rng_state[2]
    assert isinstance(rng_mt_state, tuple)

    state = checkpoint.state
    return {
        "scenario_id": checkpoint.scenario_id,
        "run_id": checkpoint.run_id,
        "initial_branch_id": checkpoint.initial_branch_id,
        "branch_id": checkpoint.branch_id,
        "seed": checkpoint.seed,
        "rng_state": [rng_version, list(rng_mt_state), rng_gauss],
        "state": {
            "tick": state.tick,
            "elapsed_time": state.elapsed_time,
            "resources": dict(state.resources),
            "connections": [
                {
                    "source_id": conn.source_id,
                    "target_id": conn.target_id,
                    "connection_type": conn.connection_type,
                }
                for conn in state.connections
            ],
            "components": {
                cid: {
                    "component_id": comp.component_id,
                    "component_type": comp.component_type,
                    "operating_state": comp.operating_state,
                    "properties": dict(comp.properties),
                    "internal_state": dict(comp.internal_state),
                    "supported_actions": list(comp.supported_actions),
                }
                for cid, comp in state.components.items()
            },
        },
        "current_observation": _serialize_observation(checkpoint.current_observation),
        "known_observations": [
            _serialize_observation(obs) for obs in checkpoint.known_observations
        ],
        "action_history": [
            {"tick": rec.tick, "action": _serialize_action(rec.action)}
            for rec in checkpoint.action_history
        ],
        "event_history": [
            {
                "event_id": ev.event_id,
                "branch_id": ev.branch_id,
                "tick": ev.tick,
                "sequence_number": ev.sequence_number,
                "event_type": ev.event_type.value,
                "participant_visible": ev.participant_visible,
                "participant_event_id": ev.participant_event_id,
                "participant_sequence_number": ev.participant_sequence_number,
                "participant_data": dict(ev.participant_data),
                "admin_data": dict(ev.admin_data),
            }
            for ev in checkpoint.event_history
        ],
        "experience_operations": [
            {
                "operation_type": op.operation_type.value,
                "action": _serialize_action(op.action) if op.action else None,
                "intervention": (
                    serialize_intervention(op.intervention) if op.intervention else None
                ),
                "new_observation": op.new_observation,
                "observation_id": op.observation_id,
                "branch_id": op.branch_id,
            }
            for op in checkpoint.experience_operations
        ],
        "pending_interventions": [
            serialize_intervention(item) for item in checkpoint.pending_interventions
        ],
        "executed_intervention_ids": list(checkpoint.executed_intervention_ids),
        "next_event_sequence": checkpoint.next_event_sequence,
        "next_participant_sequence": checkpoint.next_participant_sequence,
        "next_observation_sequence": checkpoint.next_observation_sequence,
        "next_delivery_sequence": checkpoint.next_delivery_sequence,
    }


def deserialize_checkpoint(data: dict[str, Any]) -> SimulationCheckpoint:
    """Deserialize a SimulationCheckpoint from pure JSON data."""
    raw_rng = data["rng_state"]
    rng_state: tuple[object, ...] = (
        int(raw_rng[0]),
        tuple(int(x) for x in raw_rng[1]),
        raw_rng[2],
    )

    raw_state = data["state"]
    components: dict[str, ComponentState] = {}
    for cid, raw_comp in raw_state["components"].items():
        props: dict[str, PropertyValue] = dict(raw_comp["properties"])
        internal: dict[str, PropertyValue] = dict(raw_comp["internal_state"])
        components[cid] = ComponentState(
            component_id=raw_comp["component_id"],
            component_type=raw_comp["component_type"],
            operating_state=raw_comp["operating_state"],
            properties=props,
            internal_state=internal,
            supported_actions=tuple(raw_comp["supported_actions"]),
        )
    connections = tuple(
        Connection(
            source_id=item["source_id"],
            target_id=item["target_id"],
            connection_type=item["connection_type"],
        )
        for item in raw_state["connections"]
    )
    state = StateSnapshot(
        tick=int(raw_state["tick"]),
        elapsed_time=float(raw_state["elapsed_time"]),
        components=components,
        resources={k: float(v) for k, v in raw_state["resources"].items()},
        connections=connections,
    )

    return SimulationCheckpoint(
        scenario_id=str(data["scenario_id"]),
        run_id=str(data["run_id"]),
        initial_branch_id=str(data["initial_branch_id"]),
        branch_id=str(data["branch_id"]),
        seed=int(data["seed"]),
        rng_state=rng_state,
        state=state,
        current_observation=_deserialize_observation(data["current_observation"]),
        known_observations=tuple(
            _deserialize_observation(obs) for obs in data["known_observations"]
        ),
        action_history=tuple(
            ActionRecord(
                tick=int(rec["tick"]),
                action=_deserialize_action(rec["action"]),
            )
            for rec in data["action_history"]
        ),
        event_history=tuple(
            SimulationEvent(
                event_id=ev["event_id"],
                branch_id=ev["branch_id"],
                tick=int(ev["tick"]),
                sequence_number=int(ev["sequence_number"]),
                event_type=EventType(ev["event_type"]),
                participant_visible=bool(ev["participant_visible"]),
                participant_event_id=ev["participant_event_id"],
                participant_sequence_number=ev["participant_sequence_number"],
                participant_data=dict(ev["participant_data"]),
                admin_data=dict(ev["admin_data"]),
            )
            for ev in data["event_history"]
        ),
        experience_operations=tuple(
            ExperienceOperation(
                operation_type=ExperienceOperationType(op["operation_type"]),
                action=(
                    _deserialize_action(op["action"])
                    if op["action"] is not None
                    else None
                ),
                intervention=(
                    deserialize_intervention(op["intervention"])
                    if op["intervention"] is not None
                    else None
                ),
                new_observation=bool(op["new_observation"]),
                observation_id=op["observation_id"],
                branch_id=op["branch_id"],
            )
            for op in data["experience_operations"]
        ),
        pending_interventions=tuple(
            deserialize_intervention(item) for item in data["pending_interventions"]
        ),
        executed_intervention_ids=tuple(data["executed_intervention_ids"]),
        next_event_sequence=int(data["next_event_sequence"]),
        next_participant_sequence=int(data["next_participant_sequence"]),
        next_observation_sequence=int(data["next_observation_sequence"]),
        next_delivery_sequence=int(data["next_delivery_sequence"]),
    )


class ExperimentStore:
    """SQLite-backed append-only event log, manifest store, and checkpoints."""

    def __init__(self, db_path: Path | str = "results/asl_experiments.db") -> None:
        """Open SQLite database and initialize experiment tables."""
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self._db_path),
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        """Create tables and indexes if absent."""
        with self._lock:
            cur = self._conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS experiments (
                    run_id TEXT PRIMARY KEY,
                    scenario_id TEXT NOT NULL,
                    completion_status TEXT NOT NULL,
                    started_at_utc TEXT NOT NULL,
                    completed_at_utc TEXT,
                    manifest_json TEXT NOT NULL
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    run_id TEXT NOT NULL,
                    sequence_number INTEGER NOT NULL,
                    event_id TEXT NOT NULL UNIQUE,
                    schema_version TEXT NOT NULL,
                    branch_id TEXT NOT NULL,
                    timestamp_utc TEXT NOT NULL,
                    tick INTEGER,
                    event_type TEXT NOT NULL,
                    source TEXT NOT NULL,
                    visibility TEXT NOT NULL,
                    correlation_id TEXT,
                    causation_id TEXT,
                    component_id TEXT,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (run_id, sequence_number)
                );
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_run_tick "
                "ON events (run_id, tick);"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_run_type "
                "ON events (run_id, event_type);"
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    branch_id TEXT NOT NULL,
                    tick INTEGER NOT NULL,
                    label TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    checkpoint_json TEXT NOT NULL,
                    runner_state_json TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()

    def create_experiment(self, manifest: ExperimentManifest) -> None:
        """Insert a sanitized experiment manifest row."""
        sanitized_dict = sanitize_mapping(manifest.model_dump())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO experiments (
                    run_id, scenario_id, completion_status,
                    started_at_utc, completed_at_utc, manifest_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    manifest.run_id,
                    manifest.scenario_id,
                    manifest.completion_status,
                    manifest.started_at_utc,
                    manifest.completed_at_utc,
                    json.dumps(sanitized_dict),
                ),
            )
            self._conn.commit()

    def update_manifest(self, manifest: ExperimentManifest) -> None:
        """Update status, timestamps, and metadata for an existing experiment."""
        sanitized_dict = sanitize_mapping(manifest.model_dump())
        with self._lock:
            self._conn.execute(
                """
                UPDATE experiments
                SET completion_status = ?, completed_at_utc = ?, manifest_json = ?
                WHERE run_id = ?
                """,
                (
                    manifest.completion_status,
                    manifest.completed_at_utc,
                    json.dumps(sanitized_dict),
                    manifest.run_id,
                ),
            )
            self._conn.commit()

    def get_manifest(self, run_id: str) -> ExperimentManifest | None:
        """Load ExperimentManifest by run_id or return None if missing."""
        with self._lock:
            row = self._conn.execute(
                "SELECT manifest_json FROM experiments WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        return ExperimentManifest.model_validate_json(row["manifest_json"])

    def list_experiments(self) -> tuple[ExperimentManifest, ...]:
        """Return all stored experiments ordered newest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT manifest_json FROM experiments ORDER BY started_at_utc DESC"
            ).fetchall()
        return tuple(
            ExperimentManifest.model_validate_json(row["manifest_json"]) for row in rows
        )

    def append_event(self, event: ExperimentEvent) -> None:
        """Append one ExperimentEvent after stripping any sensitive fields."""
        clean_payload = sanitize_mapping(event.payload)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO events (
                    run_id, sequence_number, event_id, schema_version,
                    branch_id, timestamp_utc, tick, event_type,
                    source, visibility, correlation_id, causation_id,
                    component_id, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.run_id,
                    event.sequence_number,
                    event.event_id,
                    event.schema_version,
                    event.branch_id,
                    event.timestamp_utc,
                    event.tick,
                    event.event_type.value,
                    event.source.value,
                    event.visibility.value,
                    event.correlation_id,
                    event.causation_id,
                    event.component_id,
                    json.dumps(clean_payload),
                ),
            )
            self._conn.commit()

    def get_events(
        self,
        run_id: str,
        *,
        after_seq: int = -1,
        limit: int | None = None,
        event_type: str | None = None,
        tick: int | None = None,
        component_id: str | None = None,
        source: str | None = None,
        visibility: str | None = None,
    ) -> tuple[ExperimentEvent, ...]:
        """Query ordered events for a run with optional filters."""
        clauses = ["run_id = ?", "sequence_number > ?"]
        params: list[Any] = [run_id, after_seq]
        if event_type is not None:
            clauses.append("event_type = ?")
            params.append(event_type)
        if tick is not None:
            clauses.append("tick = ?")
            params.append(tick)
        if component_id is not None:
            clauses.append("component_id = ?")
            params.append(component_id)
        if source is not None:
            clauses.append("source = ?")
            params.append(source)
        if visibility is not None:
            clauses.append("visibility = ?")
            params.append(visibility)

        sql = (
            "SELECT * FROM events WHERE "
            + " AND ".join(clauses)
            + " ORDER BY sequence_number ASC"
        )
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)

        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()

        return tuple(
            ExperimentEvent(
                schema_version=row["schema_version"],
                event_id=row["event_id"],
                run_id=row["run_id"],
                branch_id=row["branch_id"],
                sequence_number=int(row["sequence_number"]),
                timestamp_utc=row["timestamp_utc"],
                tick=row["tick"],
                event_type=row["event_type"],
                source=EventSource(row["source"]),
                visibility=EventVisibility(row["visibility"]),
                correlation_id=row["correlation_id"],
                causation_id=row["causation_id"],
                component_id=row["component_id"],
                payload=json.loads(row["payload_json"]),
            )
            for row in rows
        )

    def save_checkpoint(
        self,
        checkpoint_id: str,
        checkpoint: SimulationCheckpoint,
        *,
        label: str = "",
        runner_state: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Persist a SimulationCheckpoint and runner metadata in SQLite."""
        created_at = utc_now_iso()
        cp_json = json.dumps(serialize_checkpoint(checkpoint))
        runner_json = json.dumps(sanitize_mapping(runner_state or {}))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO checkpoints (
                    checkpoint_id, run_id, branch_id, tick,
                    label, created_at_utc, checkpoint_json, runner_state_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    checkpoint_id,
                    checkpoint.run_id,
                    checkpoint.branch_id,
                    checkpoint.state.tick,
                    label,
                    created_at,
                    cp_json,
                    runner_json,
                ),
            )
            self._conn.commit()
        return {
            "checkpoint_id": checkpoint_id,
            "run_id": checkpoint.run_id,
            "branch_id": checkpoint.branch_id,
            "tick": checkpoint.state.tick,
            "label": label,
            "created_at_utc": created_at,
        }

    def get_checkpoint(
        self,
        checkpoint_id: str,
    ) -> tuple[SimulationCheckpoint, dict[str, Any], dict[str, Any]] | None:
        """Load checkpoint, runner_state dict, and summary metadata."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM checkpoints WHERE checkpoint_id = ?",
                (checkpoint_id,),
            ).fetchone()
        if row is None:
            return None
        checkpoint = deserialize_checkpoint(json.loads(row["checkpoint_json"]))
        runner_state = json.loads(row["runner_state_json"])
        meta = {
            "checkpoint_id": row["checkpoint_id"],
            "run_id": row["run_id"],
            "branch_id": row["branch_id"],
            "tick": int(row["tick"]),
            "label": row["label"],
            "created_at_utc": row["created_at_utc"],
        }
        return checkpoint, runner_state, meta

    def list_checkpoints(self, run_id: str) -> tuple[dict[str, Any], ...]:
        """List saved checkpoint metadata for one experiment run."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT checkpoint_id, run_id, branch_id, tick, label, created_at_utc
                FROM checkpoints
                WHERE run_id = ?
                ORDER BY tick ASC, created_at_utc ASC
                """,
                (run_id,),
            ).fetchall()
        return tuple(
            {
                "checkpoint_id": row["checkpoint_id"],
                "run_id": row["run_id"],
                "branch_id": row["branch_id"],
                "tick": int(row["tick"]),
                "label": row["label"],
                "created_at_utc": row["created_at_utc"],
            }
            for row in rows
        )

    def export_events_jsonl(self, run_id: str) -> str:
        """Render all persisted events for run_id as newline-delimited JSON."""
        events = self.get_events(run_id)
        return "\n".join(event.model_dump_json() for event in events) + (
            "\n" if events else ""
        )

    def export_experiment(
        self,
        run_id: str,
        output_dir: Path | str,
    ) -> tuple[Path, Path]:
        """Export manifest.json and events.jsonl for offline notebook analysis."""
        manifest = self.get_manifest(run_id)
        if manifest is None:
            raise KeyError(f"Unknown experiment run_id {run_id!r}.")
        target_dir = Path(output_dir) / run_id
        target_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = target_dir / "manifest.json"
        events_path = target_dir / "events.jsonl"
        manifest_path.write_text(
            manifest.model_dump_json(indent=2) + "\n",
            encoding="utf-8",
        )
        events_path.write_text(
            self.export_events_jsonl(run_id),
            encoding="utf-8",
        )
        return manifest_path, events_path
