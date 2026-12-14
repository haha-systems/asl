# Gemma 4 E2B Quickstart Guide

Use this procedure to run live Odyssey spacecraft experiments with Gemma 4 E2B on an Apple Silicon Mac mini (or compatible local/remote server).

## 1. Prerequisites

- Install Python dependencies:
  ```sh
  uv sync
  ```
- Install frontend dependencies:
  ```sh
  cd frontend && npm install && cd ..
  ```
- Start a local OpenAI-compatible server with Gemma 4 E2B, for example:
  - **MLX LM:** `mlx_lm.server --model mlx-community/gemma-4-e2b-it-4bit --port 8080`
  - **Ollama:** `ollama serve` (after `ollama pull gemma4:e2b`), endpoint `http://127.0.0.1:11434/v1`
  - **LM Studio / Unsloth Studio:** Enable the local OpenAI-compatible server on port `1234` (or `8080`).
  - Refer to `configs/inference.local.example.json` and `configs/inference.remote.example.json`.

## 2. Start ASL

Run both the FastAPI server (`127.0.0.1:8000`) and Vite research console (`127.0.0.1:5173`):

```sh
./scripts/dev.sh
```

ASL starts normally even when no model server is running yet. You can run scripted demonstrations (`exp_a_nominal` through `exp_e_conflicting_evidence`) without a model server.

## 3. Conduct Your First Gemma 4 E2B Experiment

1. Open `http://127.0.0.1:5173` in your browser.
2. Click **New Run** in the top header.
3. Choose scenario `odyssey_human_spacecraft` and a reference experiment (start with **Experiment A — Nominal** or **Experiment C — Thermal Fault**).
4. Set **Provider Mode** to `OpenAI-Compatible HTTP` and enter your endpoint URL (e.g. `http://127.0.0.1:8080/v1`). Leave API key empty unless required. API keys are never written to disk or manifests.
5. Click **Test Connection**. Confirm status shows `CONNECTED` and pick your Gemma 4 E2B model from the discovered model selector.
6. Set sampling parameters (recommended baseline: `temperature=0.2`, `top_p=0.95`, `max_tokens=1024`), context policy (`bounded` or `full`), and tick budget (`max_ticks=12`).
7. Click **Create Experiment**, then click **Start** (or **Step** for single-tick inspection).
8. Observe live telemetry in **Spacecraft**, live streamed outputs and reported rationale in **Cognition**, and pre-execution prediction accuracy in **Predictions**.
9. Click **Fault** in the top bar at any time to inject an immediate or scheduled researcher fault (such as `coolant_pump_failure`), and observe the model's diagnosis and action decisions.
10. Use **Checkpoint** in the right inspector panel to save state and **Branch** into an isolated evaluation branch (`eval_branch_1`).
11. Click **Stop** or let the budget finish, then export **JSONL** from **Experiments** or open **Playback** to step through the recorded timeline without re-running inference.
12. Repeat the run with the same simulation seed and a different **Context Policy** (`full` vs `bounded` vs `stateless`) to compare baseline behaviours.
