"""HTTP and WebSocket FastAPI routes for the ASL research console."""

import asyncio
import contextlib
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect

from asl.engine import ScenarioDefinition
from asl.events import ExperimentEventType, ExperimentPlayback
from asl.experiments import (
    ExperimentRunner,
    list_prompt_bundles,
    list_reference_experiments,
)
from asl.inference import list_provider_profiles
from asl.scenarios.human import (
    SCENARIO_ID,
    SCENARIO_VERSION,
    SCENARIO_VERSION_V2,
    VALID_CREW_CONFIGURATIONS,
    build_odyssey_scenario,
    build_odyssey_v2_scenario,
    get_odyssey_manual,
    get_odyssey_v2_manual,
)
from asl.server.manager import (
    ExperimentManager,
    build_backend_from_payload,
    build_preset_intervention,
)
from asl.server.schemas import (
    BackendConfigPayload,
    BranchRequest,
    CheckpointRequest,
    CreateExperimentRequest,
    InterventionRequest,
    ResetExperimentRequest,
)


def create_router(
    manager: ExperimentManager,
    *,
    export_dir: Path,
) -> APIRouter:
    """Create the FastAPI router bound to ExperimentManager."""
    router = APIRouter()

    @router.get("/api/health")
    async def health() -> dict[str, str]:
        """Health check verifying server readiness without an active model server."""
        return {"status": "ok"}

    @router.get("/api/scenarios")
    async def list_scenarios() -> dict[str, Any]:
        """Return available spacecraft scenarios, topology, and manual records."""
        scenario_v1 = build_odyssey_scenario()
        manual_v1 = [asdict(rec) for rec in get_odyssey_manual()]
        scenario_v2 = build_odyssey_v2_scenario(crew_config="all_alive")
        manual_v2 = [asdict(rec) for rec in get_odyssey_v2_manual()]

        def _describe(
            scenario_obj: ScenarioDefinition,
            version_str: str,
            manual_recs: list[dict[str, Any]],
            crew_configs: list[str],
        ) -> dict[str, Any]:
            return {
                "scenario_id": SCENARIO_ID,
                "scenario_version": version_str,
                "compatibility_id": scenario_obj.compatibility_id,
                "time_step": scenario_obj.time_step,
                "crew_configurations": crew_configs,
                "components": [
                    {
                        "component_id": comp.component_id,
                        "component_type": comp.component_type,
                        "operating_state": comp.operating_state,
                        "supported_actions": list(comp.supported_actions),
                    }
                    for comp in scenario_obj.components.values()
                ],
                "connections": [
                    {
                        "source_id": conn.source_id,
                        "target_id": conn.target_id,
                        "connection_type": conn.connection_type,
                    }
                    for conn in scenario_obj.connections
                ],
                "manual_records": manual_recs,
            }

        return {
            "scenarios": [
                _describe(scenario_v1, SCENARIO_VERSION, manual_v1, []),
                _describe(
                    scenario_v2,
                    SCENARIO_VERSION_V2,
                    manual_v2,
                    list(VALID_CREW_CONFIGURATIONS),
                ),
            ]
        }

    @router.get("/api/reference-experiments")
    async def get_reference_experiments() -> dict[str, Any]:
        """Return all reproducible reference experiments A through E."""
        return {
            "experiments": [
                {
                    "experiment_id": spec.experiment_id,
                    "experiment_version": spec.experiment_version,
                    "title": spec.title,
                    "description": spec.description,
                    "seed": spec.seed,
                    "protocol": spec.protocol.model_dump(),
                    "intervention_count": len(spec.interventions),
                }
                for spec in list_reference_experiments()
            ]
        }

    @router.get("/api/prompts")
    async def list_prompts() -> dict[str, Any]:
        """Return versioned participant prompt bundles and template previews."""
        bundles = list_prompt_bundles(prompts_dir=manager.prompts_dir)
        return {"prompts": [bundle.to_api_dict() for bundle in bundles]}

    @router.get("/api/backends/providers")
    async def list_backend_providers() -> dict[str, Any]:
        """Return supported OpenAI-compatible provider profiles and capabilities."""
        return {
            "providers": [profile.to_dict() for profile in list_provider_profiles()]
        }

    @router.post("/api/backends/test")
    async def test_backend_connection(
        payload: BackendConfigPayload,
    ) -> dict[str, Any]:
        """Test connectivity, capabilities, and available models without saving keys."""
        try:
            backend = build_backend_from_payload(payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        status = await backend.check_availability()
        return {
            "available": status.available,
            "backend_name": status.backend_name,
            "backend_version": status.backend_version,
            "endpoint": status.endpoint,
            "error": status.error,
            "capabilities": asdict(status.capabilities),
            "models": [asdict(model) for model in status.models],
        }

    @router.post("/api/backends/models")
    async def discover_backend_models(
        payload: BackendConfigPayload,
    ) -> dict[str, Any]:
        """Discover models available on the configured backend."""
        try:
            backend = build_backend_from_payload(payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        status = await backend.check_availability()
        if not status.available:
            raise HTTPException(
                status_code=503,
                detail=status.error or "Backend unavailable.",
            )
        return {"models": [asdict(model) for model in status.models]}

    @router.get("/api/experiments")
    async def list_experiments() -> dict[str, Any]:
        """List all persisted and active experiments."""
        manifests = manager.store.list_experiments()
        return {
            "experiments": [
                {
                    **manifest.model_dump(),
                    "is_active": manager.get_runner(manifest.run_id) is not None,
                }
                for manifest in manifests
            ]
        }

    @router.post("/api/experiments")
    async def create_experiment(
        req: CreateExperimentRequest,
    ) -> dict[str, Any]:
        """Create and persist a new experiment run."""
        try:
            runner = manager.create_experiment(req)
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return manager.runner_summary(runner)

    @router.get("/api/experiments/{run_id}")
    async def get_experiment(run_id: str) -> dict[str, Any]:
        """Fetch live or historical experiment summary."""
        try:
            return manager.get_experiment_detail(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/api/experiments/{run_id}/events")
    async def get_experiment_events(
        run_id: str,
        after_seq: int = Query(default=-1),
        limit: int | None = Query(default=None, ge=1, le=5000),
        event_type: str | None = Query(default=None),
        tick: int | None = Query(default=None),
        component_id: str | None = Query(default=None),
        source: str | None = Query(default=None),
        visibility: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """Query persisted ordered events with optional filters."""
        if manager.store.get_manifest(run_id) is None:
            raise HTTPException(status_code=404, detail=f"Unknown run_id {run_id!r}.")
        events = manager.store.get_events(
            run_id,
            after_seq=after_seq,
            limit=limit,
            event_type=event_type,
            tick=tick,
            component_id=component_id,
            source=source,
            visibility=visibility,
        )
        return {"events": [ev.model_dump() for ev in events]}

    def _require_runner(run_id: str) -> ExperimentRunner:
        runner = manager.get_runner(run_id)
        if runner is None:
            raise HTTPException(
                status_code=404,
                detail=f"No active experiment runner for {run_id!r}.",
            )
        return runner

    @router.post("/api/experiments/{run_id}/start")
    async def start_experiment(run_id: str) -> dict[str, Any]:
        """Start asynchronous execution of an experiment."""
        runner = _require_runner(run_id)
        await runner.start()
        return {"run_id": run_id, "status": runner.status.value}

    @router.post("/api/experiments/{run_id}/pause")
    async def pause_experiment(run_id: str) -> dict[str, Any]:
        """Pause a running experiment."""
        runner = _require_runner(run_id)
        await runner.pause()
        return {"run_id": run_id, "status": runner.status.value}

    @router.post("/api/experiments/{run_id}/resume")
    async def resume_experiment(run_id: str) -> dict[str, Any]:
        """Resume a paused experiment."""
        runner = _require_runner(run_id)
        await runner.resume()
        return {"run_id": run_id, "status": runner.status.value}

    @router.post("/api/experiments/{run_id}/step")
    async def step_experiment(run_id: str) -> dict[str, Any]:
        """Execute one cognitive cycle and return updated summary."""
        runner = _require_runner(run_id)
        await runner.step_once()
        return manager.runner_summary(runner)

    @router.post("/api/experiments/{run_id}/stop")
    async def stop_experiment(run_id: str) -> dict[str, Any]:
        """Stop an experiment and finalize unresolved predictions."""
        runner = _require_runner(run_id)
        await runner.stop()
        return {"run_id": run_id, "status": runner.status.value}

    @router.post("/api/experiments/{run_id}/reset")
    async def reset_experiment(
        run_id: str,
        req: ResetExperimentRequest | None = None,
    ) -> dict[str, Any]:
        """Reset an experiment with optional new seed."""
        try:
            return await manager.reset_experiment(
                run_id,
                req.seed if req is not None else None,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/api/experiments/{run_id}/interventions")
    async def inject_intervention(
        run_id: str,
        req: InterventionRequest,
    ) -> dict[str, Any]:
        """Schedule a future intervention or inject an immediate manual fault."""
        runner = _require_runner(run_id)
        current_tick = runner.snapshot_summary()["tick"]
        try:
            if req.mode == "scheduled":
                target_tick = req.tick if req.tick is not None else current_tick + 1
                intervention = build_preset_intervention(req, target_tick=target_tick)
                await runner.schedule_intervention(intervention)
            else:
                base = build_preset_intervention(req, target_tick=current_tick + 1)
                intervention = await runner.apply_manual_intervention(
                    base.changes,
                    label=req.label,
                    metadata=base.metadata,
                )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "intervention_id": intervention.intervention_id,
            "tick": intervention.tick,
            "mode": req.mode,
        }

    @router.post("/api/experiments/{run_id}/checkpoints")
    async def create_checkpoint(
        run_id: str,
        req: CheckpointRequest,
    ) -> dict[str, Any]:
        """Create a checkpoint for the active experiment."""
        runner = _require_runner(run_id)
        return await runner.create_checkpoint(req.label)

    @router.get("/api/experiments/{run_id}/checkpoints")
    async def list_checkpoints(run_id: str) -> dict[str, Any]:
        """List saved checkpoints for run_id."""
        if manager.store.get_manifest(run_id) is None:
            raise HTTPException(status_code=404, detail=f"Unknown run_id {run_id!r}.")
        return {"checkpoints": list(manager.store.list_checkpoints(run_id))}

    @router.post("/api/experiments/{run_id}/branch")
    async def branch_experiment(
        run_id: str,
        req: BranchRequest,
    ) -> dict[str, Any]:
        """Branch a new isolated experiment run from a checkpoint."""
        try:
            branched = await manager.branch_experiment(run_id, req)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return manager.runner_summary(branched)

    @router.get("/api/experiments/{run_id}/export")
    async def export_experiment(run_id: str) -> dict[str, Any]:
        """Export manifest.json and events.jsonl to results/ and return payload."""
        try:
            manifest_path, events_path = manager.store.export_experiment(
                run_id,
                export_dir,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        manifest = manager.store.get_manifest(run_id)
        assert manifest is not None
        journal_events = manager.store.get_events(
            run_id,
            event_type=ExperimentEventType.PARTICIPANT_JOURNAL_ENTRY.value,
        )
        return {
            "run_id": run_id,
            "manifest_path": str(manifest_path),
            "events_path": str(events_path),
            "manifest": manifest.model_dump(),
            "journal_entries": [dict(ev.payload) for ev in journal_events],
            "events_jsonl": manager.store.export_events_jsonl(run_id),
        }

    @router.get("/api/experiments/{run_id}/playback")
    async def playback_experiment(run_id: str) -> dict[str, Any]:
        """Reconstruct a recorded experiment timeline without running inference."""
        try:
            playback = ExperimentPlayback(manager.store).reconstruct(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return playback.model_dump()

    @router.websocket("/ws/experiments/{run_id}")
    async def websocket_events(
        websocket: WebSocket,
        run_id: str,
        after_seq: int = Query(default=-1),
    ) -> None:
        """Stream missed persisted events followed by live events without duplicates."""
        if manager.store.get_manifest(run_id) is None:
            await websocket.close(code=4404)
            return

        await websocket.accept()
        queue = manager.subscribe(run_id)
        last_sent_seq = after_seq
        try:
            backlog = manager.store.get_events(run_id, after_seq=after_seq)
            for event in backlog:
                if event.sequence_number > last_sent_seq:
                    await websocket.send_json(event.model_dump())
                    last_sent_seq = event.sequence_number

            while True:
                recv_task = asyncio.create_task(websocket.receive_text())
                queue_task = asyncio.create_task(queue.get())
                done, pending = await asyncio.wait(
                    {recv_task, queue_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                if recv_task in done:
                    try:
                        _ = recv_task.result()
                    except WebSocketDisconnect:
                        break
                if queue_task in done:
                    event = queue_task.result()
                    if event.sequence_number > last_sent_seq:
                        await websocket.send_json(event.model_dump())
                        last_sent_seq = event.sequence_number
        except WebSocketDisconnect:
            pass
        finally:
            manager.unsubscribe(run_id, queue)

    return router
