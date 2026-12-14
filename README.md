# Arachne Spacecraft Laboratory (ASL)

Arachne Spacecraft Laboratory (ASL) is a deterministic simulation environment for continual learning research.

The project supports two spacecraft scenarios:

- **Human spacecraft:** Familiar scientific principles, specialized equipment, and unique system configurations.
- **Alien spacecraft:** Artificial physical laws, unfamiliar equipment, and unknown causal relationships.

Both scenarios share one common simulation engine.

## Research Hypotheses

ASL supports experiments for three research hypotheses:

- **H1 — Knowledge integration:** A frozen model uses new external knowledge in its internal computation.
- **H2 — Compositional reasoning:** A frozen model combines independent stored relationships to derive new knowledge.
- **H3 — Structural plasticity:** Changes to the graph structure improve how the system learns, revises, and reasons through experience.

## Project Structure

- `src/asl/engine/` — Common deterministic simulation engine.
- `src/asl/scenarios/` — Spacecraft scenario definitions.
- `src/asl/scenarios/human/` — Human spacecraft scenario (`Odyssey`).
- `src/asl/scenarios/alien/` — Alien spacecraft scenario.
- `src/asl/inference/` — Backend-independent inference protocol (`OpenAICompatibleBackend`, `ScriptedInferenceBackend`).
- `src/asl/events/` — Append-only event schemas, SQLite store, manifest sanitization, JSONL export, and offline playback.
- `src/asl/experiments/` — Model-independent experiment runner, cognitive cycle, context policies, prediction tracker, and reference experiments (A–E).
- `src/asl/server/` — FastAPI HTTP + WebSocket API server (`asl-server`).
- `frontend/` — React + TypeScript + Tailwind CSS v4 research console and Storybook design system.
- `configs/` — Example local and remote inference server configurations.
- `scripts/` — Single-command development launch script (`dev.sh`).
- `tests/` — Automated backend test suite.
- `docs/` — Architecture, engine semantics, and Gemma quickstart guides.
- `notebooks/` — Research notebooks.
- `results/` — Experimental output files.

## Documentation

- [Platform Architecture](docs/architecture.md) — Five-component design, event envelopes, isolation boundaries, and playback semantics.
- [Gemma 4 E2B Quickstart](docs/gemma_quickstart.md) — Instructions for connecting local/remote Gemma 4 E2B servers and running Odyssey experiments.
- [Common Simulation Engine](docs/engine.md) — Simulation lifecycle, state boundaries, and rule execution semantics.
- [Odyssey Operating Manual](docs/odyssey_operating_manual.md) — Participant-facing knowledge records for the Odyssey spacecraft.
- [Odyssey Engineering Specification](docs/odyssey_engineering_spec.md) — Researcher-only physical model, equations, and intervention details.

## Development Principles

- Execute simulations deterministically with explicit random seeds.
- Keep experiments reproducible.
- Maintain a strict boundary between simulation ground truth and agent observations.
- Support headless execution.
- Write simple and readable code.
- Apply ASD-STE100 principles to all documentation and comments.
- Keep external dependencies minimal.
- Keep the simulation engine independent of models, agents, and memory implementations.

## Requirements

- Python 3.12 or later.
- `uv` for dependency and environment management.

## Setup and Verification

Install Python and frontend dependencies:

```sh
uv sync
cd frontend && npm install && cd ..
```

Start the FastAPI backend and React research console together:

```sh
./scripts/dev.sh
```

Or run them separately:

```sh
uv run asl-server --port 8000
cd frontend && npm run dev
```

Run backend tests, linting, and format checks:

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

Run frontend typecheck, tests, build, and Storybook build:

```sh
cd frontend
npm run typecheck
npm run test
npm run build
npm run build-storybook
```
