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
- `src/asl/scenarios/human/` — Human spacecraft scenario.
- `src/asl/scenarios/alien/` — Alien spacecraft scenario.
- `src/asl/experiments/` — Experimental protocols and evaluation tools.
- `tests/` — Automated test suite.
- `docs/` — Architecture and research documentation.
- `notebooks/` — Research notebooks.
- `results/` — Experimental output files.

## Documentation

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

Install the package and development tools:

```sh
uv sync
```

Run the test suite:

```sh
uv run pytest
```

Run the linter:

```sh
uv run ruff check .
```

Check the code format:

```sh
uv run ruff format --check .
```
