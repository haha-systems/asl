"""Tests for the FastAPI HTTP and WebSocket research server."""

from pathlib import Path

from fastapi.testclient import TestClient

from asl.server import create_app


def test_server_lifecycle_websocket_reconnect_interventions_and_export(
    tmp_path: Path,
) -> None:
    """Verify HTTP controls, WebSocket catch-up, checkpoints, and playback."""
    app = create_app(
        db_path=tmp_path / "server.db",
        export_dir=tmp_path / "exports",
    )
    with TestClient(app) as client:
        # 1. Server boots cleanly with no running model server.
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}

        scenarios = client.get("/api/scenarios")
        assert scenarios.status_code == 200
        assert scenarios.json()["scenarios"][0]["scenario_id"] == (
            "odyssey_human_spacecraft"
        )
        assert len(scenarios.json()["scenarios"][0]["components"]) == 9

        refs = client.get("/api/reference-experiments")
        assert refs.status_code == 200
        assert len(refs.json()["experiments"]) == 7

        # Unreachable OpenAI server returns available=False cleanly.
        bad_test = client.post(
            "/api/backends/test",
            json={
                "backend_type": "openai_compatible",
                "base_url": "http://127.0.0.1:59999/v1",
                "timeout_s": 0.5,
            },
        )
        assert bad_test.status_code == 200
        assert bad_test.json()["available"] is False

        # Scripted backend connection test succeeds.
        good_test = client.post(
            "/api/backends/test",
            json={
                "backend_type": "scripted",
                "scripted_experiment_id": "exp_c_thermal",
            },
        )
        assert good_test.status_code == 200
        assert good_test.json()["available"] is True

        # 2. Create experiment and step once.
        created = client.post(
            "/api/experiments",
            json={
                "scenario_id": "odyssey_human_spacecraft",
                "reference_experiment_id": "exp_c_thermal",
                "backend": {
                    "backend_type": "scripted",
                    "scripted_experiment_id": "exp_c_thermal",
                },
            },
        )
        assert created.status_code == 200
        run_id = created.json()["manifest"]["run_id"]

        step_1 = client.post(f"/api/experiments/{run_id}/step")
        assert step_1.status_code == 200
        assert step_1.json()["tick"] == 1

        # 3. Connect WebSocket, read backlog, disconnect, step again, reconnect
        # with after_seq to verify missed-event recovery without duplicates.
        first_seqs: list[int] = []
        with client.websocket_connect(f"/ws/experiments/{run_id}?after_seq=-1") as ws:
            events_resp = client.get(f"/api/experiments/{run_id}/events")
            expected_count = len(events_resp.json()["events"])
            for _ in range(expected_count):
                msg = ws.receive_json()
                first_seqs.append(msg["sequence_number"])

        assert first_seqs == list(range(expected_count))
        last_seen = first_seqs[-1]

        # Inject manual researcher intervention while disconnected and step.
        interv = client.post(
            f"/api/experiments/{run_id}/interventions",
            json={
                "mode": "manual",
                "preset": "reduced_solar_generation",
                "label": "manual_eclipse",
                "params": {"illumination": 0.4},
            },
        )
        assert interv.status_code == 200

        step_2 = client.post(f"/api/experiments/{run_id}/step")
        assert step_2.status_code == 200
        assert step_2.json()["tick"] == 2

        missed_seqs: list[int] = []
        with client.websocket_connect(
            f"/ws/experiments/{run_id}?after_seq={last_seen}"
        ) as ws2:
            all_now = client.get(f"/api/experiments/{run_id}/events").json()["events"]
            expected_missed = len(all_now) - expected_count
            for _ in range(expected_missed):
                msg = ws2.receive_json()
                missed_seqs.append(msg["sequence_number"])

        assert missed_seqs[0] == last_seen + 1
        assert len(set(first_seqs).intersection(missed_seqs)) == 0
        assert first_seqs + missed_seqs == list(range(len(all_now)))

        # 4. Checkpoint, branch, stop, export, and recorded playback.
        cp = client.post(
            f"/api/experiments/{run_id}/checkpoints",
            json={"label": "at_tick_2"},
        )
        assert cp.status_code == 200
        cp_id = cp.json()["checkpoint_id"]

        branch = client.post(
            f"/api/experiments/{run_id}/branch",
            json={
                "checkpoint_id": cp_id,
                "branch_id": "eval_branch",
                "evaluation_phase": True,
                "disable_context_writes": True,
            },
        )
        assert branch.status_code == 200
        assert branch.json()["manifest"]["branch_id"] == "eval_branch"

        stop_res = client.post(f"/api/experiments/{run_id}/stop")
        assert stop_res.status_code == 200
        assert stop_res.json()["status"] == "stopped"

        export_res = client.get(f"/api/experiments/{run_id}/export")
        assert export_res.status_code == 200
        assert Path(export_res.json()["manifest_path"]).exists()
        assert Path(export_res.json()["events_path"]).exists()

        final_events = client.get(f"/api/experiments/{run_id}/events").json()["events"]
        playback_res = client.get(f"/api/experiments/{run_id}/playback")
        assert playback_res.status_code == 200
        assert playback_res.json()["mode"] == "recorded_playback"
        assert len(playback_res.json()["frames"]) == len(final_events)

        # 5. Structured output flag propagates through backend test and run manifest.
        structured_test = client.post(
            "/api/backends/test",
            json={
                "backend_type": "scripted",
                "scripted_experiment_id": "exp_a_nominal",
                "native_structured_output": True,
            },
        )
        assert structured_test.status_code == 200
        assert (
            structured_test.json()["capabilities"]["native_structured_output"] is True
        )

        structured_run = client.post(
            "/api/experiments",
            json={
                "scenario_id": "odyssey_human_spacecraft",
                "reference_experiment_id": "exp_a_nominal",
                "backend": {
                    "backend_type": "scripted",
                    "scripted_experiment_id": "exp_a_nominal",
                    "native_structured_output": True,
                },
                "protocol": {"output_mode": "native_json_schema"},
            },
        )
        assert structured_run.status_code == 200
        manifest = structured_run.json()["manifest"]
        assert manifest["output_mode"] == "native_json_schema"
        assert manifest["response_schema_name"] == "participant_response"
        assert manifest["response_schema_hash"].startswith("sha256:")
        assert manifest["response_schema"]["additionalProperties"] is False
