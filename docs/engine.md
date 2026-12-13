# Common Simulation Engine

The common simulation engine (`asl.engine`) executes deterministic simulations for Arachne Spacecraft Laboratory (ASL).

The engine has no knowledge of physical laws, spacecraft domains, language models, agents, or memory systems. Scenarios define all component meanings, rules, actions, and observation limits.

## Architecture and Ownership

- **Authoritative state:** `SimulationEngine` owns the simulation state and the random number generator.
- **Immutable snapshots:** `StateSnapshot`, `ComponentState`, and `Observation` are frozen data structures with read-only mappings. External callers cannot modify them.
- **Participant boundary:** `SimulationParticipantView` (implementing `ParticipantInterface`) exposes only `reset(seed)`, `observe()`, `act(action)`, and `step()`.
- **Evaluation boundary:** `GroundTruthInspector` exposes read-only ground-truth state, rule metadata, action history, random seed, and time step for experimental evaluation.

## Simulation State Model

Each `StateSnapshot` contains:

- `tick`: Current discrete simulation tick (`0` after reset).
- `elapsed_time`: Elapsed simulation time (`tick * time_step`).
- `components`: Mapping of component identifiers to `ComponentState` objects. Each component has `component_id`, `component_type`, `operating_state`, `properties`, `internal_state`, and `supported_actions`.
- `resources`: Mapping of resource identifiers to numeric quantities (`float`).
- `connections`: Sorted tuple of directed `Connection` records between components.

Component properties and internal state entries support `bool`, `int`, finite `float`, and `str` values.

## Simulation Lifecycle

1. **Configure:** Register components, resources, connections, rules, action handlers, and an `ObservationSpec` using `ScenarioBuilder.build()`.
2. **Initialize or Reset (`reset(seed)`):** Validate the integer `seed`, create a dedicated `random.Random(seed)` instance, restore initial component and resource state at `tick = 0` and `elapsed_time = 0.0`, clear the action history, and return the initial `Observation`.
3. **Observe (`observe()`):** Project the current ground-truth state through `ObservationSpec` and return an `Observation`. This operation does not advance time, alter state, or consume random numbers.
4. **Act (`act(action)`):** Validate the target component, supported action list, registered handler, and stateful preconditions. If invalid, return `ActionResult(accepted=False, ...)` with state, RNG, and history unchanged. If valid, apply the handler changes atomically at the current tick, append an `ActionRecord`, and return `ActionResult(accepted=True, ...)`.
5. **Step (`step()`):** Evaluate all rules against the current state snapshot, resolve and apply all proposed changes atomically, increment `tick` by `1`, update `elapsed_time`, and return the new `Observation`.
6. **Replay (`replay(seed, action_history, total_ticks)`):** Reset the engine with `seed`, execute each recorded action at its recorded tick, advance through `total_ticks`, and return the final `Observation`.

## Rule Execution Semantics

### Snapshot Isolation and Evaluation Order

- All rules evaluate in canonical `(priority, rule_id)` order against the same pre-step `StateSnapshot`.
- Lower `priority` integers execute before higher integers.
- One rule never observes changes proposed by another rule during the same `step()`.
- Registration order never changes execution order or state resolution.

### State Change Primitives

Rules and action handlers return sequences of `StateChange` objects:

- `SetComponentProperty` and `AddComponentPropertyDelta`
- `SetInternalState` and `AddInternalStateDelta`
- `SetOperatingState`
- `SetResourceQuantity` and `AddResourceDelta`

### Conflict Resolution and Atomicity

The engine groups proposals by canonical target key and sorts each group by `(priority, source_id, proposal_index)`:

1. **All additive deltas (`Add*Delta`):** The engine sums all deltas in canonical order. For resources, the engine clamps the result to optional `min_quantity` and `max_quantity` bounds.
2. **All identical absolute sets (`Set*`):** When all proposals assign the same value (keeping `bool` distinct from `int`), the engine applies that value. Resource sets clamp to optional bounds.
3. **Conflicting absolute sets or mixed set and delta proposals:**
   - Under `ConflictPolicy.REJECT`: The engine raises `ConflictingStateChangeError`.
   - Under `ConflictPolicy.PRIORITY`: The proposals with the lowest `priority` integer win. If equal-priority proposals still disagree or mix sets and deltas, the engine raises `ConflictingStateChangeError`.

If any rule, handler, or conflict check raises an exception during `step()` or `act()`, the engine restores the random generator state and leaves ground-truth state, tick, time, and action history unchanged.

## Determinism Guarantees

- The engine never reads wall-clock time or global `random` state.
- All collections inside snapshots and scenario definitions use deterministic sorted order.
- Identical scenarios, seeds, and action sequences always produce identical ground-truth states and observations.
