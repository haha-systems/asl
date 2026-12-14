# Common Simulation Engine

The common simulation engine (`asl.engine`) executes deterministic simulations for Arachne Spacecraft Laboratory (ASL).

The engine has no knowledge of physical laws, spacecraft domains, language models, agents, or memory systems. Scenarios define all component meanings, rules, actions, permissions, and observation limits.

## Architecture and Ownership

- **Authoritative state:** `SimulationEngine` owns the simulation state, random number generator, pending interventions, action history, event history, and experience trace.
- **Immutable snapshots:** `StateSnapshot`, `ComponentState`, `Observation`, `SimulationEvent`, `ParticipantEvent`, `ExperienceTrace`, and `SimulationCheckpoint` are frozen data structures with read-only mappings. External callers cannot modify them.
- **Participant boundary:** `SimulationParticipantView` (implementing `ParticipantInterface`) exposes only `reset(seed)`, `observe()`, `act(action)`, and `step()`. Treat `ParticipantInterface` as an API boundary, not a security sandbox. Future agents receive only explicitly permitted operations and observations.
- **Administrative boundary:** `SimulationEngine` and `GroundTruthInspector` expose ground-truth state, rule metadata, checkpointing, branching, scheduled interventions, administrative event histories, and experience traces.

## Scenario Versioning and Stateless Callbacks

- **Explicit scenario identity and version:** Every `ScenarioBuilder` and `ScenarioDefinition` requires `scenario_id` and `scenario_version`. Both values enter the `compatibility_id` hash.
- **Behavior changes require a version change:** `compatibility_id` hashes structural scenario metadata, not Python function bytecode. Any change to rule or action handler behavior requires a new `scenario_version` so incompatible checkpoints and traces are rejected.
- **Stateless rule and action callbacks:** Rule evaluators and action handlers must be stateless functions of their context. All mutable simulation state must reside inside `SimulationEngine`.

## Simulation State Model

Each `StateSnapshot` contains:

- `tick`: Current discrete simulation tick (`0` after reset).
- `elapsed_time`: Elapsed simulation time (`tick * time_step`).
- `components`: Mapping of component identifiers to `ComponentState` objects. Each component has `component_id`, `component_type`, `operating_state`, `properties`, `internal_state`, and `supported_actions`.
- `resources`: Mapping of resource identifiers to numeric quantities (`float`).
- `connections`: Sorted tuple of directed `Connection` records between components.

Component properties and internal state entries support `bool`, `int`, finite `float`, and `str` values.

## Simulation Lifecycle

1. **Configure:** Register components, resources, connections, rules, action handlers, `ObservationSpec`, and optional `ActionPermissionSpec` using `ScenarioBuilder(scenario_id, scenario_version, ...).build()`.
2. **Initialize or Reset (`reset(seed, run_id=..., branch_id=...)`):** Validate `seed`, establish a new `run_id` distinct from the current run, create a dedicated `random.Random(seed)` instance, restore initial state at `tick = 0`, clear histories and interventions, mint the initial observation, record `SIMULATION_INITIALIZED`, and return the initial `Observation`.
3. **Observe (`observe()` vs `deliver_observation()`):** `observe()` returns the current `Observation` as a pure read without advancing time, altering state, consuming random numbers, or recording events. `deliver_observation(new_observation=..., observation_id=...)` records an `OBSERVATION_DELIVERED` event with an independent `delivery_id`. `SimulationParticipantView` routes `reset()`, `observe()`, and `step()` through `deliver_observation()`.
4. **Act (`act(action)`):** Enforce participant action permissions first, then validate component, supported action, handler, and preconditions. Record `ExperienceOperation(ACT, action=action)` for every validated attempt. If rejected, record `ACTION_REJECTED` with complete diagnostics in `admin_data`, filter the participant reason via `ActionRejectionVisibility`, leave physical state and RNG unchanged, and return `ActionResult(accepted=False, ...)`. If accepted, apply changes atomically, mint a new `Observation`, append an `ActionRecord`, record `ACTION_ACCEPTED`, and return `ActionResult(accepted=True, ...)`.
5. **Step (`step()`):** Execute scheduled interventions for `tick + 1`, evaluate all rules, resolve and apply all changes atomically, increment `tick`, update `elapsed_time`, record `INTERVENTION_EXECUTED` (hidden) and `STEP_COMPLETED`, mint a new `Observation`, and return it.
6. **State Replay (`replay(seed, action_history, total_ticks, interventions=...)`):** Reconstruct physical ground-truth state from a seed, accepted `ActionRecord` items, and scheduled interventions.
7. **Experience Replay (`replay_experience(trace)`):** Reconstruct the complete participant interaction history (`ExperienceTrace`) in exact original order, preserving accepted actions, rejected actions with parameters, observation deliveries, steps, intervention timing, participant outcomes, and all observation and event identities.

## Participant Action Permissions

`ActionPermissionSpec` separates action permissions from `ObservationSpec` visibility:

- Each `ComponentActionPermission` defines `allowed_actions` and an optional opaque `public_id`.
- When configured, `act()` resolves `action.component_id` through the permission map before any internal validation.
- Participants can act on components with hidden internal identifiers or types via their opaque `public_id`.
- Attempts to address an internal component identifier that has an opaque `public_id`, or an unpermitted component, fail at permission enforcement.
- Rejected actions return filtered participant reasons while administrative `ACTION_REJECTED` events retain full `diagnostic_reason` and `rejection_category` fields.

## Run, Branch, Observation, and Delivery Identity

The engine separates five identifiers and never consumes random numbers to generate them:

- **`run_id`:** Identifies an independent simulation experience. `reset()` establishes a new `run_id` unless explicitly restoring or replaying an existing run.
- **`branch_id`:** Identifies a counterfactual continuation within a run. Branches preserve inherited observation identities and distinguish newly minted observations and events.
- **`content_hash`:** SHA-256 digest computed strictly from visible fields of an `Observation`. Two observations with identical visible content share one `content_hash`.
- **`observation_id`:** Identifies a specific observation occurrence within an experience (`"<run_id>:<branch_id>:obs<seq>"`). Independent runs have distinct `observation_id` values even when seeds and visible states match. New observations created after steps, accepted actions, or explicit `deliver_observation(new_observation=True)` calls receive new `observation_id` values even if `content_hash` is unchanged. Observation identity establishes provenance, not statistical independence or evidential weight.
- **`delivery_id`:** Identifies one delivery of an observation (`"<run_id>:<branch_id>:del<seq>"`) using an independent delivery counter. Repeated deliveries of the same state preserve `observation_id` while issuing distinct `delivery_id` values.

## Structured Event History

The engine records ordered `SimulationEvent` records with monotonic `sequence_number` values and `<run_id>:<branch_id>:e<seq>` identifiers.

- **Administrative vs participant separation:** `INTERVENTION_EXECUTED` events and `admin_data` payloads never appear in `participant_event_history()`.
- **Independent participant sequences:** Participant-visible events use an independent `participant_sequence_number` counter and `<run_id>:<branch_id>:p<seq>` identifiers, and deliveries use `<run_id>:<branch_id>:del<seq>`. Hidden interventions never produce gaps in participant event or delivery identifier sequences.

## Scheduled Interventions and Rule Execution Semantics

### Per-Tick Execution Order

During `step()` from `current_tick` to `next_tick = current_tick + 1`:

1. Select pending `ScheduledIntervention` items with `intervention.tick == next_tick` in deterministic `(priority, intervention_id)` order.
2. Apply due intervention changes to the pre-step `StateSnapshot` using the scenario `ConflictPolicy` to produce `rule_input_state`.
3. Evaluate all rules in canonical `(priority, rule_id)` order against `RuleContext(state=rule_input_state, ...)`.
4. Apply all rule proposals to `rule_input_state` at `next_tick` and `next_elapsed_time`.
5. Commit state, move executed interventions to executed history, record `INTERVENTION_EXECUTED` and `STEP_COMPLETED`, and mint one new `Observation`.

If any intervention, rule, or conflict check raises an exception during `step()` or `act()`, the engine restores the random generator state and leaves state, pending interventions, histories, and counters unchanged.

### Snapshot Isolation, State Changes, and Conflict Resolution

- All rules evaluate against the same `rule_input_state` in `(priority, rule_id)` order. Lower `priority` integers execute first.
- Rules, handlers, and interventions propose `SetComponentProperty`, `AddComponentPropertyDelta`, `SetInternalState`, `AddInternalStateDelta`, `SetOperatingState`, `SetResourceQuantity`, and `AddResourceDelta`.
- Additive deltas on the same target sum in `(priority, source_id, proposal_index)` order (resources clamp to optional bounds). Identical `Set*` values apply without conflict (`bool` stays distinct from `int`). Conflicting `Set*` values or mixed set/delta proposals raise `ConflictingStateChangeError` under `ConflictPolicy.REJECT`, or resolve to the lowest `priority` integer under `ConflictPolicy.PRIORITY` (raising on equal-priority ties).

## Checkpoints, Branches, and Evaluation Isolation

- **Checkpointing:** `checkpoint()` creates an immutable `SimulationCheckpoint` containing all state, RNG state, histories, `experience_operations`, known observations, and sequence counters without advancing time, consuming RNG, or recording events.
- **Restoration:** `restore(checkpoint, branch_id=...)` validates `scenario_id` (`compatibility_id`), state invariants, RNG state, histories, and branch uniqueness before mutating engine attributes. Invalid or incompatible checkpoints raise `CheckpointError` atomically.
- **Independent branches:** `SimulationEngine.branch(branch_id)` and `GroundTruthInspector.branch(branch_id)` create independent engine copies without altering the active simulation.
- **Evaluation isolation requirement:** Future agent evaluation must run against isolated copies of agent memory on independent simulation branches. Evaluation questions, answers, and scores must not modify active agent memory or become learning experiences.
