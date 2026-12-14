"""Tests for the common deterministic simulation engine."""

import math
import random
from collections.abc import Sequence
from dataclasses import FrozenInstanceError, replace

import pytest

from asl.engine import (
    Action,
    ActionContext,
    ActionPermissionSpec,
    ActionRecord,
    ActionRejectionVisibility,
    AddComponentPropertyDelta,
    AddResourceDelta,
    CheckpointError,
    ComponentActionPermission,
    ComponentObservationSpec,
    ComponentSpec,
    ConflictingStateChangeError,
    ConflictPolicy,
    Connection,
    EventType,
    FunctionActionHandler,
    FunctionRule,
    InterventionError,
    Observation,
    ObservationSpec,
    ParticipantInterface,
    PropertyValue,
    ReplayError,
    ResourceSpec,
    RuleContext,
    ScenarioBuilder,
    ScenarioConfigurationError,
    ScenarioDefinition,
    ScheduledIntervention,
    SetComponentProperty,
    SetInternalState,
    SetOperatingState,
    SetResourceQuantity,
    SimulationEngine,
    StateChange,
    StateChangeError,
    StateSnapshot,
)


def _build_test_scenario(
    *,
    scenario_id: str = "test_scenario",
    scenario_version: str = "1.0.0",
    time_step: float = 0.5,
    fault_prob: float = 0.0,
    initial_tokens: float = 5.0,
    reverse_registration: bool = False,
    conflict_policy: ConflictPolicy = ConflictPolicy.REJECT,
) -> ScenarioDefinition:
    """Build a minimal three-component, one-resource scenario for engine tests."""
    builder = ScenarioBuilder(
        scenario_id=scenario_id,
        scenario_version=scenario_version,
        time_step=time_step,
        conflict_policy=conflict_policy,
    )

    components = [
        ComponentSpec(
            component_id="node_a",
            component_type="producer",
            operating_state="active",
            properties={"rate": 4, "enabled": True, "mode": "nominal"},
            internal_state={"wear": 0, "fault_prob": fault_prob},
            supported_actions=("set_enabled", "repair"),
        ),
        ComponentSpec(
            component_id="node_b",
            component_type="relay",
            operating_state="active",
            properties={"throughput": 1.0, "active_flag": True},
            internal_state={"hidden_gain": 2},
            supported_actions=(),
        ),
        ComponentSpec(
            component_id="node_c",
            component_type="consumer",
            operating_state="active",
            properties={"demand": 2, "cycles": 0, "status": "ok"},
            internal_state={"starved_ticks": 0},
            supported_actions=("set_demand",),
        ),
    ]
    if reverse_registration:
        components = list(reversed(components))
    for component in components:
        builder.register_component(component)

    builder.register_resource(
        ResourceSpec(
            resource_id="tokens",
            initial_quantity=initial_tokens,
            min_quantity=0.0,
            max_quantity=20.0,
        )
    )

    connections = [
        Connection(source_id="node_a", target_id="node_b", connection_type="link"),
        Connection(source_id="node_b", target_id="node_c", connection_type="link"),
    ]
    if reverse_registration:
        connections = list(reversed(connections))
    for connection in connections:
        builder.register_connection(connection)

    def produce_tokens(ctx: RuleContext) -> Sequence[StateChange]:
        node_a = ctx.state.components["node_a"]
        if node_a.operating_state == "active" and node_a.properties["enabled"] is True:
            rate = node_a.properties["rate"]
            assert isinstance(rate, int)
            return [
                AddResourceDelta(resource_id="tokens", delta=rate),
                SetInternalState(
                    component_id="node_a",
                    key="wear",
                    value=int(node_a.internal_state["wear"]) + 1,
                ),
            ]
        return ()

    def propagate_relay(ctx: RuleContext) -> Sequence[StateChange]:
        sources = ctx.state.connected_sources("node_b", connection_type="link")
        upstream_active = all(
            ctx.state.components[src].operating_state == "active"
            and ctx.state.components[src].properties["enabled"] is True
            for src in sources
        )
        next_state = "active" if upstream_active else "standby"
        return [
            SetOperatingState(component_id="node_b", operating_state=next_state),
            SetComponentProperty(
                component_id="node_b",
                property_name="active_flag",
                value=upstream_active,
            ),
        ]

    def consume_tokens(ctx: RuleContext) -> Sequence[StateChange]:
        node_c = ctx.state.components["node_c"]
        sources = ctx.state.connected_sources("node_c", connection_type="link")
        relay_ok = all(
            ctx.state.components[src].operating_state == "active" for src in sources
        )
        if not relay_ok:
            return [
                SetOperatingState(component_id="node_c", operating_state="offline"),
                SetComponentProperty(
                    component_id="node_c",
                    property_name="status",
                    value="no_upstream",
                ),
            ]

        demand = node_c.properties["demand"]
        assert isinstance(demand, int)
        available = ctx.state.resources["tokens"]
        if available >= float(demand):
            return [
                AddResourceDelta(resource_id="tokens", delta=-demand),
                SetOperatingState(component_id="node_c", operating_state="active"),
                SetComponentProperty(
                    component_id="node_c",
                    property_name="status",
                    value="ok",
                ),
                AddComponentPropertyDelta(
                    component_id="node_c",
                    property_name="cycles",
                    delta=1,
                ),
            ]
        return [
            SetOperatingState(component_id="node_c", operating_state="starved"),
            SetComponentProperty(
                component_id="node_c",
                property_name="status",
                value="low_tokens",
            ),
            SetInternalState(
                component_id="node_c",
                key="starved_ticks",
                value=int(node_c.internal_state["starved_ticks"]) + 1,
            ),
        ]

    def stochastic_fault(ctx: RuleContext) -> Sequence[StateChange]:
        node_a = ctx.state.components["node_a"]
        prob = node_a.internal_state["fault_prob"]
        assert isinstance(prob, float)
        if (
            node_a.operating_state == "active"
            and prob > 0.0
            and ctx.rng.random() < prob
        ):
            return [
                SetOperatingState(
                    component_id="node_a",
                    operating_state="faulted",
                ),
                SetComponentProperty(
                    component_id="node_a",
                    property_name="mode",
                    value="fault",
                ),
            ]
        return ()

    rules = [
        FunctionRule(rule_id="produce_tokens", priority=10, evaluator=produce_tokens),
        FunctionRule(rule_id="propagate_relay", priority=20, evaluator=propagate_relay),
        FunctionRule(rule_id="consume_tokens", priority=30, evaluator=consume_tokens),
        FunctionRule(
            rule_id="stochastic_fault",
            priority=40,
            evaluator=stochastic_fault,
        ),
    ]
    if reverse_registration:
        rules = list(reversed(rules))
    for rule in rules:
        builder.register_rule(rule)

    def validate_set_enabled(state: StateSnapshot, action: Action) -> str | None:
        if "enabled" not in action.parameters:
            return "Missing required parameter 'enabled'."
        if not isinstance(action.parameters["enabled"], bool):
            return "Parameter 'enabled' must be a bool."
        if state.components[action.component_id].operating_state == "faulted":
            return "Cannot toggle a faulted component."
        return None

    def execute_set_enabled(
        ctx: ActionContext,
        action: Action,
    ) -> Sequence[StateChange]:
        _ = ctx
        enabled = action.parameters["enabled"]
        return [
            SetComponentProperty(
                component_id=action.component_id,
                property_name="enabled",
                value=enabled,
            )
        ]

    def validate_repair(state: StateSnapshot, action: Action) -> str | None:
        if state.components[action.component_id].operating_state != "faulted":
            return "Component is not faulted."
        return None

    def execute_repair(ctx: ActionContext, action: Action) -> Sequence[StateChange]:
        _ = ctx
        return [
            SetOperatingState(
                component_id=action.component_id,
                operating_state="active",
            ),
            SetComponentProperty(
                component_id=action.component_id,
                property_name="mode",
                value="nominal",
            ),
            SetInternalState(component_id=action.component_id, key="wear", value=0),
        ]

    def validate_set_demand(state: StateSnapshot, action: Action) -> str | None:
        _ = state
        demand = action.parameters.get("demand")
        if isinstance(demand, bool) or not isinstance(demand, int):
            return "Parameter 'demand' must be an int."
        if demand < 0 or demand > 10:
            return "Parameter 'demand' must be between 0 and 10."
        return None

    def execute_set_demand(
        ctx: ActionContext,
        action: Action,
    ) -> Sequence[StateChange]:
        _ = ctx
        return [
            SetComponentProperty(
                component_id=action.component_id,
                property_name="demand",
                value=action.parameters["demand"],
            )
        ]

    builder.register_action_handler(
        "set_enabled",
        FunctionActionHandler(validate_set_enabled, execute_set_enabled),
        component_type="producer",
    )
    builder.register_action_handler(
        "repair",
        FunctionActionHandler(validate_repair, execute_repair),
        component_type="producer",
    )
    builder.register_action_handler(
        "set_demand",
        FunctionActionHandler(validate_set_demand, execute_set_demand),
        component_type="consumer",
    )

    builder.set_observation_spec(
        ObservationSpec(
            components={
                "node_a": ComponentObservationSpec(
                    observable_properties=("enabled", "mode"),
                    expose_operating_state=True,
                    expose_supported_actions=True,
                ),
                "node_c": ComponentObservationSpec(
                    observable_properties=("demand", "status", "cycles"),
                    expose_operating_state=True,
                    expose_supported_actions=False,
                ),
            },
            observable_resources=("tokens",),
        )
    )
    return builder.build()


def test_registration_and_validation_errors() -> None:
    """Verify valid registration and rejection of invalid scenario configurations."""
    scenario = _build_test_scenario()
    assert tuple(scenario.components.keys()) == ("node_a", "node_b", "node_c")
    assert tuple(scenario.resources.keys()) == ("tokens",)
    assert len(scenario.connections) == 2

    with pytest.raises(ScenarioConfigurationError):
        ScenarioBuilder("s", "1.0.0", time_step=0.0)

    with pytest.raises(ScenarioConfigurationError):
        ScenarioBuilder("s", "1.0.0", time_step=True)  # type: ignore[arg-type]

    with pytest.raises(ScenarioConfigurationError):
        ScenarioBuilder("", "1.0.0")

    with pytest.raises(ScenarioConfigurationError):
        ScenarioBuilder("s", "")

    with pytest.raises(ScenarioConfigurationError):
        ComponentSpec(
            component_id="bad_nan",
            component_type="generic",
            operating_state="active",
            properties={"x": math.nan},
        )

    with pytest.raises(ScenarioConfigurationError):
        ResourceSpec(
            resource_id="bad_bounds",
            initial_quantity=5.0,
            min_quantity=10.0,
            max_quantity=15.0,
        )

    with pytest.raises(ScenarioConfigurationError):
        ResourceSpec(
            resource_id="bool_qty",
            initial_quantity=True,  # type: ignore[arg-type]
        )

    dup_comp_builder = ScenarioBuilder("dup_comp", "1.0.0")
    comp = ComponentSpec("c1", "t", "on")
    dup_comp_builder.register_component(comp)
    with pytest.raises(ScenarioConfigurationError):
        dup_comp_builder.register_component(comp)

    dup_res_builder = ScenarioBuilder("dup_res", "1.0.0")
    res = ResourceSpec("r1", 1.0)
    dup_res_builder.register_resource(res)
    with pytest.raises(ScenarioConfigurationError):
        dup_res_builder.register_resource(res)

    bad_conn_builder = ScenarioBuilder("bad_conn", "1.0.0")
    bad_conn_builder.register_component(comp)
    bad_conn_builder.register_connection(Connection("c1", "missing"))
    with pytest.raises(ScenarioConfigurationError):
        bad_conn_builder.build()

    bad_obs_builder = ScenarioBuilder("bad_obs", "1.0.0")
    bad_obs_builder.register_component(ComponentSpec("c1", "t", "on", {"a": 1}))
    bad_obs_builder.set_observation_spec(
        ObservationSpec(
            components={
                "c1": ComponentObservationSpec(observable_properties=("missing",))
            }
        )
    )
    with pytest.raises(ScenarioConfigurationError):
        bad_obs_builder.build()


def test_rule_snapshot_isolation_and_canonical_order() -> None:
    """Verify that rules evaluate one pre-step snapshot in canonical order."""
    seen_order: list[str] = []
    seen_values: list[PropertyValue] = []

    builder = ScenarioBuilder("rule_iso", "1.0.0", time_step=0.25)
    builder.register_component(
        ComponentSpec("comp", "t", "active", properties={"val": 10})
    )

    def rule_beta(ctx: RuleContext) -> Sequence[StateChange]:
        seen_order.append("beta")
        seen_values.append(ctx.state.components["comp"].properties["val"])
        return []

    def rule_alpha(ctx: RuleContext) -> Sequence[StateChange]:
        seen_order.append("alpha")
        seen_values.append(ctx.state.components["comp"].properties["val"])
        return [SetComponentProperty("comp", "val", 99)]

    def rule_first(ctx: RuleContext) -> Sequence[StateChange]:
        seen_order.append("first")
        seen_values.append(ctx.state.components["comp"].properties["val"])
        return []

    builder.register_rule(FunctionRule("beta", rule_beta, priority=5))
    builder.register_rule(FunctionRule("alpha", rule_alpha, priority=5))
    builder.register_rule(FunctionRule("first", rule_first, priority=1))

    engine = SimulationEngine(builder.build(), seed=1)
    engine.step()

    assert seen_order == ["first", "alpha", "beta"]
    assert seen_values == [10, 10, 10]
    state = engine.ground_truth_state()
    assert state.tick == 1
    assert state.elapsed_time == pytest.approx(0.25)
    assert state.components["comp"].properties["val"] == 99


def test_resource_production_consumption_and_clamping() -> None:
    """Verify additive resource deltas and upper/lower bounds clamping."""
    scenario = _build_test_scenario(initial_tokens=5.0)
    engine = SimulationEngine(scenario, seed=42)

    # Tick 1: +4 (node_a) -2 (node_c) = +2 -> 7.0
    obs = engine.step()
    assert obs.resources["tokens"] == pytest.approx(7.0)
    assert obs.components["node_c"].properties["cycles"] == 1

    # Advance until tokens hit max_quantity=20.0 (5 + 2*k -> hits 20 at tick 8).
    for _ in range(9):
        obs = engine.step()
    assert obs.resources["tokens"] == pytest.approx(20.0)


def test_component_dependencies_and_conditional_transitions() -> None:
    """Verify upstream dependency propagation, starvation, and recovery."""
    scenario = _build_test_scenario(initial_tokens=1.0)
    engine = SimulationEngine(scenario, seed=7)

    # Tick 1: initial tokens=1.0 < demand=2, so node_c starves while node_a adds +4.
    obs1 = engine.step()
    assert obs1.components["node_c"].operating_state == "starved"
    assert obs1.components["node_c"].properties["status"] == "low_tokens"
    assert obs1.resources["tokens"] == pytest.approx(5.0)

    # Tick 2: tokens=5.0 >= demand=2, so node_c recovers to active.
    obs2 = engine.step()
    assert obs2.components["node_c"].operating_state == "active"
    assert obs2.components["node_c"].properties["status"] == "ok"

    # Disable node_a -> tick 3 node_b turns standby while node_c saw active node_b.
    res = engine.act(Action("node_a", "set_enabled", {"enabled": False}))
    assert res.accepted is True
    obs3 = engine.step()
    truth3 = engine.ground_truth_state()
    assert truth3.components["node_b"].operating_state == "standby"
    assert obs3.components["node_c"].operating_state == "active"

    # Tick 4: node_c observes node_b standby and transitions to offline.
    obs4 = engine.step()
    assert obs4.components["node_c"].operating_state == "offline"
    assert obs4.components["node_c"].properties["status"] == "no_upstream"


def test_stochastic_transition_and_repair_action() -> None:
    """Verify conditional stochastic failure via RNG and repair action."""
    scenario = _build_test_scenario(fault_prob=1.0)
    engine = SimulationEngine(scenario, seed=3)

    obs1 = engine.step()
    assert obs1.components["node_a"].operating_state == "faulted"
    assert obs1.components["node_a"].properties["mode"] == "fault"

    denied = engine.act(Action("node_a", "set_enabled", {"enabled": False}))
    assert denied.accepted is False
    assert denied.reason is not None

    repaired = engine.act(Action("node_a", "repair"))
    assert repaired.accepted is True
    obs_after = engine.observe()
    assert obs_after.components["node_a"].operating_state == "active"
    assert obs_after.components["node_a"].properties["mode"] == "nominal"
    assert engine.ground_truth_state().components["node_a"].internal_state["wear"] == 0


def test_action_validation_leaves_state_unchanged() -> None:
    """Verify invalid actions are rejected without changing state, RNG, or history."""
    scenario = _build_test_scenario()
    engine = SimulationEngine(scenario, seed=11)
    engine.step()
    before_state = engine.ground_truth_state()
    before_history = engine.action_history()

    invalid_actions = [
        Action("unknown_node", "set_enabled", {"enabled": False}),
        Action("node_a", "unsupported_op"),
        Action("node_a", "set_enabled", {"enabled": "yes"}),
        Action("node_c", "set_demand", {"demand": 99}),
        Action("node_c", "set_demand", {"demand": True}),
        Action("node_a", "repair"),
    ]
    for action in invalid_actions:
        result = engine.act(action)
        assert result.accepted is False
        assert result.tick == before_state.tick
        assert result.reason is not None
        assert engine.ground_truth_state() == before_state
        assert engine.action_history() == before_history


def test_observation_isolation_and_immutability() -> None:
    """Verify observation boundaries, participant isolation, and immutability."""
    raw_props: dict[str, PropertyValue] = {
        "rate": 4,
        "enabled": True,
        "mode": "nominal",
    }
    spec = ComponentSpec(
        component_id="node_a",
        component_type="producer",
        operating_state="active",
        properties=raw_props,
    )
    raw_props["rate"] = 999
    assert spec.properties["rate"] == 4

    scenario = _build_test_scenario()
    engine = SimulationEngine(scenario, seed=5)
    participant = engine.participant_interface()
    inspector = engine.ground_truth_inspector()

    assert isinstance(participant, ParticipantInterface)
    assert not hasattr(participant, "ground_truth_state")
    assert not hasattr(participant, "_engine")

    obs_a = participant.observe()
    obs_b = participant.observe()
    assert obs_a == obs_b
    assert obs_a.tick == 0
    assert obs_a.elapsed_time == 0.0

    # Hidden components, properties, internal state, and connections are excluded.
    assert "node_b" not in obs_a.components
    assert "rate" not in obs_a.components["node_a"].properties
    assert obs_a.components["node_c"].supported_actions == ()
    assert not hasattr(obs_a, "connections")
    assert not hasattr(obs_a, "rules")

    # Inspector exposes read-only ground truth.
    truth = inspector.state()
    assert "node_b" in truth.components
    assert truth.components["node_a"].properties["rate"] == 4
    assert truth.components["node_b"].internal_state["hidden_gain"] == 2
    assert len(truth.connections) == 2
    assert tuple(meta.rule_id for meta in inspector.rules()) == (
        "produce_tokens",
        "propagate_relay",
        "consume_tokens",
        "stochastic_fault",
    )

    with pytest.raises(FrozenInstanceError):
        obs_a.tick = 99  # type: ignore[misc]
    with pytest.raises(TypeError):
        obs_a.components["node_a"].properties["mode"] = "hacked"  # type: ignore[index]
    with pytest.raises(FrozenInstanceError):
        truth.tick = 99  # type: ignore[misc]
    with pytest.raises(TypeError):
        truth.resources["tokens"] = 999.0  # type: ignore[index]


def test_deterministic_execution_across_runs_and_registration_order() -> None:
    """Verify identical seeds and actions produce identical results."""
    scenario_a = _build_test_scenario(fault_prob=0.35, reverse_registration=False)
    scenario_b = _build_test_scenario(fault_prob=0.35, reverse_registration=True)

    engine_a = SimulationEngine(scenario_a, seed=12345)
    engine_b = SimulationEngine(scenario_b, seed=12345)

    # Corrupt global random state between engines; engine RNG must be independent.
    random.seed(999)
    _ = random.random()

    actions_at_tick: dict[int, list[Action]] = {
        0: [Action("node_c", "set_demand", {"demand": 3})],
        2: [Action("node_a", "set_enabled", {"enabled": False})],
        4: [Action("node_a", "set_enabled", {"enabled": True})],
    }

    for tick in range(8):
        for action in actions_at_tick.get(tick, []):
            res_a = engine_a.act(action)
            res_b = engine_b.act(action)
            assert res_a == res_b
        if tick == 3:
            random.seed(1)
        obs_a = engine_a.step()
        obs_b = engine_b.step()
        assert obs_a.content_hash == obs_b.content_hash
        assert obs_a.components == obs_b.components
        assert obs_a.resources == obs_b.resources
        assert obs_a.observation_id != obs_b.observation_id
        assert engine_a.ground_truth_state() == engine_b.ground_truth_state()

    # Different seeds produce distinct stochastic trajectories.
    diverged = False
    for other_seed in range(1, 20):
        other = SimulationEngine(_build_test_scenario(fault_prob=0.5), seed=other_seed)
        baseline = SimulationEngine(_build_test_scenario(fault_prob=0.5), seed=0)
        for _ in range(5):
            if other.step().content_hash != baseline.step().content_hash:
                diverged = True
                break
        if diverged:
            break
    assert diverged


def test_reset_and_deterministic_replay() -> None:
    """Verify reset restores state/RNG and replay matches full run history."""
    scenario = _build_test_scenario(fault_prob=0.25)
    engine = SimulationEngine(scenario, seed=99)

    engine.act(Action("node_c", "set_demand", {"demand": 3}))
    engine.act(Action("node_c", "set_demand", {"demand": 1}))
    engine.step()
    engine.step()
    if engine.ground_truth_state().components["node_a"].operating_state == "faulted":
        engine.act(Action("node_a", "repair"))
    else:
        engine.act(Action("node_a", "set_enabled", {"enabled": False}))
    engine.step()
    engine.act(Action("node_c", "set_demand", {"demand": 4}))

    original_run_id = engine.run_id
    final_truth = engine.ground_truth_state()
    final_obs = engine.observe()
    history = engine.action_history()
    assert len(history) == 4
    assert final_truth.tick == 3

    # Reset restores tick 0, clears history, and establishes a new run_id.
    reset_obs = engine.reset(99)
    assert reset_obs.tick == 0
    assert reset_obs.elapsed_time == 0.0
    assert engine.action_history() == ()
    assert engine.run_id != original_run_id

    replay_engine = SimulationEngine(scenario, seed=0)
    replayed_obs = replay_engine.replay(
        seed=99,
        action_history=history,
        total_ticks=3,
        run_id=original_run_id,
    )
    assert replayed_obs == final_obs
    assert replay_engine.ground_truth_state() == final_truth
    assert replay_engine.action_history() == history

    with pytest.raises(ReplayError):
        replay_engine.replay(seed=True, action_history=())  # type: ignore[arg-type]

    with pytest.raises(ReplayError):
        replay_engine.replay(
            seed=99,
            action_history=(
                ActionRecord(
                    tick=2,
                    action=Action("node_c", "set_demand", {"demand": 1}),
                ),
                ActionRecord(
                    tick=1,
                    action=Action("node_c", "set_demand", {"demand": 2}),
                ),
            ),
        )

    with pytest.raises(ReplayError):
        replay_engine.replay(
            seed=99,
            action_history=(
                ActionRecord(
                    tick=0,
                    action=Action("node_a", "repair"),
                ),
            ),
        )


def test_conflicting_state_changes_reject_and_priority_policies() -> None:
    """Verify REJECT and PRIORITY conflict resolution and atomic rollback."""
    # 1. Identical Set proposals do not conflict under REJECT.
    agree_builder = ScenarioBuilder(
        "agree",
        "1.0.0",
        conflict_policy=ConflictPolicy.REJECT,
    )
    agree_builder.register_component(
        ComponentSpec("n", "t", "active", properties={"flag": False})
    )
    agree_builder.register_rule(
        FunctionRule(
            "r1",
            lambda _ctx: [SetComponentProperty("n", "flag", True)],
            priority=1,
        )
    )
    agree_builder.register_rule(
        FunctionRule(
            "r2",
            lambda _ctx: [SetComponentProperty("n", "flag", True)],
            priority=2,
        )
    )
    agree_engine = SimulationEngine(agree_builder.build(), seed=1)
    agree_engine.step()
    assert agree_engine.ground_truth_state().components["n"].properties["flag"] is True

    # 2. bool True vs int 1 must be treated as conflicting values.
    bool_int_builder = ScenarioBuilder(
        "bool_int",
        "1.0.0",
        conflict_policy=ConflictPolicy.REJECT,
    )
    bool_int_builder.register_component(
        ComponentSpec("n", "t", "active", properties={"flag": False})
    )
    bool_int_builder.register_rule(
        FunctionRule(
            "r_bool",
            lambda _ctx: [SetComponentProperty("n", "flag", True)],
            priority=1,
        )
    )
    bool_int_builder.register_rule(
        FunctionRule(
            "r_int",
            lambda _ctx: [SetComponentProperty("n", "flag", 1)],
            priority=2,
        )
    )
    bool_int_engine = SimulationEngine(bool_int_builder.build(), seed=1)
    before_state = bool_int_engine.ground_truth_state()
    with pytest.raises(ConflictingStateChangeError) as exc_info:
        bool_int_engine.step()
    assert exc_info.value.target == ("property", "n", "flag")
    assert set(exc_info.value.sources) == {"r_bool", "r_int"}
    assert bool_int_engine.ground_truth_state() == before_state

    # 3. Mixed Set and Add proposals conflict under REJECT and roll back RNG too.
    mixed_builder = ScenarioBuilder(
        "mixed",
        "1.0.0",
        conflict_policy=ConflictPolicy.REJECT,
    )
    mixed_builder.register_component(ComponentSpec("n", "t", "active"))
    mixed_builder.register_resource(ResourceSpec("tokens", 10.0))

    def rng_and_set(ctx: RuleContext) -> Sequence[StateChange]:
        _ = ctx.rng.random()
        return [SetResourceQuantity("tokens", 5.0)]

    mixed_builder.register_rule(FunctionRule("setter", rng_and_set, priority=1))
    mixed_builder.register_rule(
        FunctionRule(
            "adder",
            lambda _ctx: [AddResourceDelta("tokens", 2.0)],
            priority=2,
        )
    )
    mixed_engine = SimulationEngine(mixed_builder.build(), seed=42)
    with pytest.raises(ConflictingStateChangeError):
        mixed_engine.step()
    assert mixed_engine.ground_truth_state().tick == 0
    assert mixed_engine.ground_truth_state().resources["tokens"] == pytest.approx(10.0)
    # Verify RNG was rolled back: resetting and sampling matches engine RNG state.
    expected_rng = random.Random(42)
    assert mixed_engine._rng.random() == expected_rng.random()

    # 4. PRIORITY policy picks lowest priority integer regardless of registration order.
    prio_builder = ScenarioBuilder(
        "prio",
        "1.0.0",
        conflict_policy=ConflictPolicy.PRIORITY,
    )
    prio_builder.register_component(
        ComponentSpec("n", "t", "active", properties={"mode": "init"})
    )
    prio_builder.register_resource(ResourceSpec("tokens", 10.0))
    prio_builder.register_rule(
        FunctionRule(
            "low_prio",
            lambda _ctx: [
                SetComponentProperty("n", "mode", "loser"),
                AddResourceDelta("tokens", 3.0),
            ],
            priority=20,
        )
    )
    prio_builder.register_rule(
        FunctionRule(
            "high_prio",
            lambda _ctx: [
                SetComponentProperty("n", "mode", "winner"),
                AddResourceDelta("tokens", 1.0),
            ],
            priority=5,
        )
    )
    prio_engine = SimulationEngine(prio_builder.build(), seed=1)
    prio_engine.step()
    prio_state = prio_engine.ground_truth_state()
    assert prio_state.components["n"].properties["mode"] == "winner"
    # Pure additive deltas still combine across different priorities.
    assert prio_state.resources["tokens"] == pytest.approx(14.0)

    # 5. Equal-priority conflict still raises even under PRIORITY policy.
    tie_builder = ScenarioBuilder(
        "tie",
        "1.0.0",
        conflict_policy=ConflictPolicy.PRIORITY,
    )
    tie_builder.register_component(
        ComponentSpec("n", "t", "active", properties={"mode": "init"})
    )
    tie_builder.register_rule(
        FunctionRule(
            "tie_a",
            lambda _ctx: [SetComponentProperty("n", "mode", "a")],
            priority=1,
        )
    )
    tie_builder.register_rule(
        FunctionRule(
            "tie_b",
            lambda _ctx: [SetComponentProperty("n", "mode", "b")],
            priority=1,
        )
    )
    tie_engine = SimulationEngine(tie_builder.build(), seed=1)
    with pytest.raises(ConflictingStateChangeError):
        tie_engine.step()
    assert tie_engine.ground_truth_state().tick == 0
    assert tie_engine.ground_truth_state().components["n"].properties["mode"] == "init"

    # 6. Invalid StateChange targets raise StateChangeError and roll back cleanly.
    bad_change_builder = ScenarioBuilder("bad_change", "1.0.0")
    bad_change_builder.register_component(ComponentSpec("n", "t", "active"))
    bad_change_builder.register_rule(
        FunctionRule(
            "bad_target",
            lambda _ctx: [SetComponentProperty("missing", "x", 1)],
        )
    )
    bad_engine = SimulationEngine(bad_change_builder.build(), seed=1)
    with pytest.raises(StateChangeError):
        bad_engine.step()
    assert bad_engine.ground_truth_state().tick == 0


def test_checkpoint_and_restore_continuation_and_validation() -> None:
    """Verify exact continuation after restore and rejection of invalid checkpoints."""
    scenario = _build_test_scenario(fault_prob=0.35)
    other_scenario = _build_test_scenario(time_step=1.0, fault_prob=0.35)
    assert scenario.compatibility_id != other_scenario.compatibility_id
    reversed_scenario = _build_test_scenario(
        fault_prob=0.35,
        reverse_registration=True,
    )
    assert scenario.compatibility_id == reversed_scenario.compatibility_id

    engine = SimulationEngine(scenario, seed=2025)
    participant = engine.participant_interface()
    assert not hasattr(participant, "checkpoint")
    assert not hasattr(participant, "restore")
    assert not hasattr(participant, "schedule_intervention")

    engine.schedule_intervention(
        ScheduledIntervention(
            intervention_id="rate_boost",
            tick=4,
            priority=5,
            changes=(SetComponentProperty("node_a", "rate", 6),),
        )
    )
    engine.act(Action("node_c", "set_demand", {"demand": 3}))
    engine.step()
    engine.step()

    rng_before = engine._rng.getstate()
    events_before = engine.event_history()
    cp = engine.checkpoint()
    # Creating a checkpoint must not consume RNG, advance time, or record events.
    assert engine._rng.getstate() == rng_before
    assert engine.event_history() == events_before
    assert cp.state.tick == 2

    # Advance original engine for 4 more ticks.
    for _ in range(4):
        engine.step()
    expected_state = engine.ground_truth_state()
    expected_obs = engine.observe()
    expected_events = engine.event_history()

    # Restore checkpoint on a fresh engine and verify exact continuation.
    restored = SimulationEngine(scenario, seed=1)
    restored_obs = restored.restore(cp)
    assert restored_obs == _build_obs_at_checkpoint(cp, scenario)
    for _ in range(4):
        restored.step()
    assert restored.ground_truth_state() == expected_state
    assert restored.observe() == expected_obs
    assert restored.event_history() == expected_events

    # Reject incompatible or corrupted checkpoints without modifying engine state.
    guard_engine = SimulationEngine(scenario, seed=7)
    guard_engine.step()
    guard_state = guard_engine.ground_truth_state()
    guard_events = guard_engine.event_history()
    guard_rng = guard_engine._rng.getstate()

    invalid_checkpoints = [
        replace(cp, scenario_id="scenario:wrong"),
        replace(cp, rng_state=("bad",)),
        replace(cp, next_event_sequence=0),
        replace(cp, state=replace(cp.state, tick=-1)),
    ]
    for bad_cp in invalid_checkpoints:
        with pytest.raises(CheckpointError):
            guard_engine.restore(bad_cp)
        assert guard_engine.ground_truth_state() == guard_state
        assert guard_engine.event_history() == guard_events
        assert guard_engine._rng.getstate() == guard_rng

    incompatible_engine = SimulationEngine(other_scenario, seed=7)
    with pytest.raises(CheckpointError):
        incompatible_engine.restore(cp)


def _build_obs_at_checkpoint(
    cp: object,
    scenario: ScenarioDefinition,
) -> object:
    """Helper to compute expected observation for a restored checkpoint."""
    temp = SimulationEngine(scenario, seed=0)
    return temp.restore(cp)  # type: ignore[arg-type]


def test_independent_simulation_branches() -> None:
    """Verify independent simulation branches and unambiguous event identities."""
    scenario = _build_test_scenario(fault_prob=0.25)
    main = SimulationEngine(scenario, seed=55, branch_id="main")
    main.step()
    main.step()
    prefix_len = len(main.event_history())

    branch_a = main.branch("branch_a")
    branch_b = main.branch("branch_b")

    # Apply different actions and interventions on each branch.
    branch_a.act(Action("node_c", "set_demand", {"demand": 4}))
    branch_b.schedule_intervention(
        ScheduledIntervention(
            intervention_id="drop_tokens",
            tick=3,
            priority=1,
            changes=(SetResourceQuantity("tokens", 0.0),),
        )
    )
    branch_a.step()
    branch_b.step()

    # Main engine remains untouched at tick 2.
    assert main.ground_truth_state().tick == 2
    assert len(main.event_history()) == prefix_len

    # Branches diverged independently.
    assert branch_a.ground_truth_state().components["node_c"].properties["demand"] == 4
    assert branch_b.ground_truth_state().components["node_c"].properties["demand"] == 2
    assert (
        branch_a.ground_truth_state().resources["tokens"]
        != branch_b.ground_truth_state().resources["tokens"]
    )

    # Post-branch event IDs are disjoint across branches while sharing the prefix.
    ids_a = {event.event_id for event in branch_a.event_history()[prefix_len:]}
    ids_b = {event.event_id for event in branch_b.event_history()[prefix_len:]}
    assert ids_a
    assert ids_b
    assert ids_a.isdisjoint(ids_b)

    # Reusing an existing or ancestor branch name is rejected.
    with pytest.raises(CheckpointError):
        main.branch("main")
    with pytest.raises(CheckpointError):
        branch_a.branch("main")


def test_scheduled_interventions_ordering_conflicts_and_rollback() -> None:
    """Verify intervention timing, ordering, conflict resolution, and rollback."""
    # 1. Intervention executes BEFORE rules at its scheduled tick.
    scenario = _build_test_scenario(initial_tokens=5.0)
    engine = SimulationEngine(scenario, seed=1)

    # Tick 1: fault node_a before rules run -> produce_tokens does not run,
    # node_b turns standby, and tokens remain 5 - 2 = 3 (node_c saw active node_b).
    engine.schedule_intervention(
        ScheduledIntervention(
            intervention_id="fail_a",
            tick=1,
            priority=10,
            changes=(SetOperatingState("node_a", "faulted"),),
            metadata={"cause": "injected_fault"},
        )
    )
    # Tick 2: recover node_a and change governing rate before rules run.
    engine.schedule_intervention(
        ScheduledIntervention(
            intervention_id="recover_and_boost",
            tick=2,
            priority=5,
            changes=(
                SetOperatingState("node_a", "active"),
                SetComponentProperty("node_a", "rate", 10),
            ),
        )
    )

    engine.step()
    truth1 = engine.ground_truth_state()
    assert truth1.components["node_a"].operating_state == "faulted"
    assert truth1.components["node_a"].internal_state["wear"] == 0
    assert truth1.components["node_b"].operating_state == "standby"
    assert truth1.resources["tokens"] == pytest.approx(3.0)

    # Participants see outcomes via observations, never the intervention schedule.
    assert not hasattr(engine.participant_interface(), "scheduled_interventions")
    assert all(
        ev.event_type is not EventType.INTERVENTION_EXECUTED
        for ev in engine.participant_event_history()
    )

    engine.step()
    truth2 = engine.ground_truth_state()
    assert truth2.components["node_a"].operating_state == "active"
    assert truth2.components["node_a"].properties["rate"] == 10
    assert truth2.components["node_b"].operating_state == "active"
    # Node_c was offline on rule evaluation snapshot (saw standby node_b) so no consume:
    # 3.0 + 10.0 = 13.0.
    assert truth2.resources["tokens"] == pytest.approx(13.0)
    assert engine.scheduled_interventions() == ()
    assert engine.executed_intervention_ids() == ("fail_a", "recover_and_boost")

    # 2. Invalid intervention schedules are rejected.
    with pytest.raises(InterventionError):
        ScheduledIntervention(
            "bad_tick",
            tick=0,
            priority=0,
            changes=(AddResourceDelta("tokens", 1),),
        )
    with pytest.raises(InterventionError):
        engine.schedule_intervention(
            ScheduledIntervention(
                "past_tick",
                tick=2,
                priority=0,
                changes=(AddResourceDelta("tokens", 1),),
            )
        )
    with pytest.raises(InterventionError):
        engine.schedule_intervention(
            ScheduledIntervention(
                "fail_a",
                tick=3,
                priority=0,
                changes=(AddResourceDelta("tokens", 1),),
            )
        )

    # 3. Priority conflict resolution and atomic rollback on REJECT conflict.
    prio_scenario = _build_test_scenario(conflict_policy=ConflictPolicy.PRIORITY)
    prio_engine = SimulationEngine(prio_scenario, seed=2)
    prio_engine.schedule_intervention(
        ScheduledIntervention(
            "low_prio",
            tick=1,
            priority=20,
            changes=(SetComponentProperty("node_a", "rate", 9),),
        )
    )
    prio_engine.schedule_intervention(
        ScheduledIntervention(
            "high_prio",
            tick=1,
            priority=1,
            changes=(SetComponentProperty("node_a", "rate", 7),),
        )
    )
    prio_engine.step()
    assert prio_engine.ground_truth_state().components["node_a"].properties["rate"] == 7

    reject_engine = SimulationEngine(
        _build_test_scenario(conflict_policy=ConflictPolicy.REJECT),
        seed=2,
    )
    reject_engine.schedule_intervention(
        ScheduledIntervention(
            "c1",
            tick=1,
            priority=1,
            changes=(SetComponentProperty("node_a", "rate", 1),),
        )
    )
    reject_engine.schedule_intervention(
        ScheduledIntervention(
            "c2",
            tick=1,
            priority=2,
            changes=(SetComponentProperty("node_a", "rate", 2),),
        )
    )
    before_state = reject_engine.ground_truth_state()
    before_events = reject_engine.event_history()
    before_rng = reject_engine._rng.getstate()
    with pytest.raises(ConflictingStateChangeError):
        reject_engine.step()
    assert reject_engine.ground_truth_state() == before_state
    assert reject_engine.event_history() == before_events
    assert reject_engine._rng.getstate() == before_rng
    assert len(reject_engine.scheduled_interventions()) == 2


def test_structured_event_history_duplicate_observations_and_replay() -> None:
    """Verify event sequence, duplicate observation identity, and replay match."""
    scenario = _build_test_scenario(fault_prob=0.2)
    engine = SimulationEngine(scenario, seed=77, branch_id="run")
    participant = engine.participant_interface()

    # Pure observe() must not record an OBSERVATION_DELIVERED event.
    pure_obs = engine.observe()
    assert len(engine.event_history()) == 1
    assert engine.event_history()[0].event_type is EventType.SIMULATION_INITIALIZED

    # Repeated participant deliveries share observation_id but get unique delivery_ids.
    delivered_1 = participant.observe()
    delivered_2 = participant.observe()
    assert delivered_1 == pure_obs
    assert delivered_1 == delivered_2
    assert delivered_1.observation_id == delivered_2.observation_id

    delivery_events = [
        ev
        for ev in engine.participant_event_history()
        if ev.event_type is EventType.OBSERVATION_DELIVERED
    ]
    assert len(delivery_events) == 2
    assert delivery_events[0].data["observation_id"] == delivered_1.observation_id
    assert delivery_events[1].data["observation_id"] == delivered_2.observation_id
    assert (
        delivery_events[0].data["delivery_id"] != delivery_events[1].data["delivery_id"]
    )

    # Exercise accepted action, rejected action, intervention, and step events.
    engine.schedule_intervention(
        ScheduledIntervention(
            "loss",
            tick=1,
            priority=1,
            changes=(AddResourceDelta("tokens", -3.0),),
            metadata={"reason": "leak"},
        )
    )
    participant.act(Action("node_c", "set_demand", {"demand": 3}))
    participant.act(Action("node_a", "repair"))
    participant.step()

    admin_events = engine.event_history()
    participant_events = engine.participant_event_history()

    # Administrative event sequence numbers are contiguous; IDs are unique.
    assert [ev.sequence_number for ev in admin_events] == list(range(len(admin_events)))
    assert len({ev.event_id for ev in admin_events}) == len(admin_events)
    assert EventType.INTERVENTION_EXECUTED in {ev.event_type for ev in admin_events}

    # Participant event history hides INTERVENTION_EXECUTED and stays contiguous.
    assert [ev.sequence_number for ev in participant_events] == list(
        range(len(participant_events))
    )
    assert EventType.INTERVENTION_EXECUTED not in {
        ev.event_type for ev in participant_events
    }

    # Replay reproduces identical ground truth and deterministic event stream.
    clean_engine = SimulationEngine(scenario, seed=77, branch_id="clean")
    clean_engine.schedule_intervention(
        ScheduledIntervention(
            "loss",
            tick=1,
            priority=1,
            changes=(AddResourceDelta("tokens", -3.0),),
            metadata={"reason": "leak"},
        )
    )
    clean_engine.act(Action("node_c", "set_demand", {"demand": 3}))
    clean_engine.step()

    replay_engine = SimulationEngine(scenario, seed=0, branch_id="replay")
    replay_engine.replay(
        seed=77,
        action_history=clean_engine.action_history(),
        total_ticks=1,
        interventions=(
            ScheduledIntervention(
                "loss",
                tick=1,
                priority=1,
                changes=(AddResourceDelta("tokens", -3.0),),
                metadata={"reason": "leak"},
            ),
        ),
        run_id=clean_engine.run_id,
        branch_id="clean",
    )
    assert replay_engine.ground_truth_state() == clean_engine.ground_truth_state()
    assert replay_engine.event_history() == clean_engine.event_history()
    assert replay_engine.ground_truth_state() == engine.ground_truth_state()


def test_observation_and_action_rejection_filtering() -> None:
    """Verify configurable component, resource, and rejection detail filtering."""

    def _build_filtered_scenario(
        visibility: ActionRejectionVisibility,
        *,
        expose_resources: bool = False,
    ) -> ScenarioDefinition:
        builder = ScenarioBuilder("filtered", "1.0.0")
        builder.register_component(
            ComponentSpec(
                "secret_node",
                "hidden_type",
                "active",
                properties={"hidden_prop": 42, "public_prop": 7},
                supported_actions=("ping",),
            )
        )
        builder.register_resource(ResourceSpec("fuel", 10.0))
        builder.register_action_handler(
            "ping",
            FunctionActionHandler(
                validator=lambda _s, a: (
                    "hidden rule limit exceeded" if a.parameters.get("x") == 9 else None
                ),
                executor=lambda _c, _a: [],
            ),
        )
        builder.set_observation_spec(
            ObservationSpec(
                components={
                    "secret_node": ComponentObservationSpec(
                        observable_properties=("public_prop",),
                        expose_operating_state=False,
                        expose_supported_actions=False,
                        expose_component_id=False,
                        expose_component_type=False,
                    )
                },
                observable_resources=("fuel",),
                expose_resources=expose_resources,
                action_rejection_visibility=visibility,
            )
        )
        return builder.build()

    generic_engine = SimulationEngine(
        _build_filtered_scenario(ActionRejectionVisibility.GENERIC),
        seed=1,
    )
    obs = generic_engine.observe()
    assert obs.resources == {}
    assert "secret_node" not in obs.components
    masked_comp = obs.components["component_0"]
    assert masked_comp.component_id is None
    assert masked_comp.component_type is None
    assert masked_comp.operating_state is None
    assert masked_comp.supported_actions == ()
    assert dict(masked_comp.properties) == {"public_prop": 7}

    # Hidden component vs nonexistent component rejections are indistinguishable.
    rej_hidden = generic_engine.act(Action("secret_node", "ping", {"x": 9}))
    rej_missing = generic_engine.act(Action("does_not_exist", "ping"))
    assert rej_hidden.accepted is False
    assert rej_missing.accepted is False
    assert rej_hidden.reason == "Action rejected."
    assert rej_missing.reason == "Action rejected."

    # Administrative event history still retains complete diagnostic details.
    admin_rejections = [
        ev
        for ev in generic_engine.event_history()
        if ev.event_type is EventType.ACTION_REJECTED
    ]
    assert admin_rejections[0].admin_data["diagnostic_reason"] == (
        "hidden rule limit exceeded"
    )
    assert admin_rejections[1].admin_data["rejection_category"] == "unknown_component"

    # NONE hides rejection reason completely; DETAILED exposes full message.
    none_engine = SimulationEngine(
        _build_filtered_scenario(ActionRejectionVisibility.NONE, expose_resources=True),
        seed=1,
    )
    assert none_engine.observe().resources == {"fuel": 10.0}
    assert none_engine.act(Action("secret_node", "ping", {"x": 9})).reason is None

    detailed_engine = SimulationEngine(
        _build_filtered_scenario(ActionRejectionVisibility.DETAILED),
        seed=1,
    )
    assert (
        detailed_engine.act(Action("secret_node", "ping", {"x": 9})).reason
        == "hidden rule limit exceeded"
    )


def test_evaluation_isolation_via_ground_truth_inspector() -> None:
    """Verify GroundTruthInspector branches for evaluation without mutating state."""
    scenario = _build_test_scenario(fault_prob=0.1)
    active = SimulationEngine(scenario, seed=12, branch_id="active")
    active.step()
    active.schedule_intervention(
        ScheduledIntervention(
            "future_drop",
            tick=3,
            priority=1,
            changes=(AddResourceDelta("tokens", -2.0),),
        )
    )

    inspector = active.ground_truth_inspector()
    active_state_before = inspector.state()
    active_events_before = inspector.event_history()
    active_interventions_before = inspector.scheduled_interventions()

    eval_branch = inspector.branch("eval_probe")
    eval_branch.act(Action("node_c", "set_demand", {"demand": 5}))
    eval_branch.step()
    eval_branch.step()

    # Active simulation state, RNG, events, and scheduled interventions stay untouched.
    assert inspector.state() == active_state_before
    assert inspector.event_history() == active_events_before
    assert inspector.scheduled_interventions() == active_interventions_before
    assert eval_branch.ground_truth_state().tick == 3
    assert eval_branch.executed_intervention_ids() == ("future_drop",)
    assert active.executed_intervention_ids() == ()


def test_scenario_version_rejects_incompatible_checkpoint() -> None:
    """Verify scenario_version changes compatibility_id and rejects checkpoints."""
    scenario_v1 = _build_test_scenario(scenario_id="lab_env", scenario_version="1.0.0")
    scenario_v2 = _build_test_scenario(scenario_id="lab_env", scenario_version="1.0.1")
    scenario_other = _build_test_scenario(
        scenario_id="other_env",
        scenario_version="1.0.0",
    )

    assert scenario_v1.compatibility_id != scenario_v2.compatibility_id
    assert scenario_v1.compatibility_id != scenario_other.compatibility_id

    engine_v1 = SimulationEngine(scenario_v1, seed=10)
    engine_v1.step()
    cp_v1 = engine_v1.checkpoint()

    engine_v2 = SimulationEngine(scenario_v2, seed=20)
    engine_v2.step()
    before_state = engine_v2.ground_truth_state()
    before_events = engine_v2.event_history()

    with pytest.raises(CheckpointError):
        engine_v2.restore(cp_v1)
    assert engine_v2.ground_truth_state() == before_state
    assert engine_v2.event_history() == before_events

    engine_other = SimulationEngine(scenario_other, seed=20)
    with pytest.raises(CheckpointError):
        engine_other.restore(cp_v1)


def test_experience_replay_preserves_rejections_deliveries_and_identities() -> None:
    """Verify experience replay reproduces full interaction history and IDs."""
    scenario = _build_test_scenario(fault_prob=0.25)
    engine = SimulationEngine(scenario, seed=42, run_id="exp-run-1", branch_id="main")
    participant = engine.participant_interface()

    # Initial repeated deliveries + accepted/rejected actions + intervention + step.
    obs_init_a = participant.observe()
    obs_init_b = participant.observe()
    assert obs_init_a.observation_id == obs_init_b.observation_id

    res_accept = participant.act(Action("node_c", "set_demand", {"demand": 4}))
    res_reject_param = participant.act(Action("node_c", "set_demand", {"demand": 99}))
    res_reject_missing = participant.act(Action("unknown_node", "repair"))
    assert res_accept.accepted is True
    assert res_reject_param.accepted is False
    assert res_reject_missing.accepted is False

    engine.schedule_intervention(
        ScheduledIntervention(
            "drop_tokens",
            tick=1,
            priority=1,
            changes=(AddResourceDelta("tokens", -2.0),),
            metadata={"cause": "test"},
        )
    )
    obs_step_1 = participant.step()
    assert obs_step_1.tick == 1

    # Branch and continue interaction on the counterfactual branch.
    branched = engine.branch("cf-1")
    cf_participant = branched.participant_interface()
    cf_obs_inherited = cf_participant.observe()
    assert cf_obs_inherited.observation_id == obs_step_1.observation_id
    cf_res = cf_participant.act(Action("node_c", "set_demand", {"demand": 2}))
    assert cf_res.accepted is True
    cf_obs_2 = cf_participant.step()
    assert cf_obs_2.tick == 2

    trace = branched.experience_trace()
    replay_engine = SimulationEngine(scenario, seed=0)
    replay_result = replay_engine.replay_experience(trace)

    assert replay_result.final_observation == branched.observe()
    assert replay_result.action_results == (
        res_accept,
        res_reject_param,
        res_reject_missing,
        cf_res,
    )
    assert replay_result.delivered_observations == (
        obs_init_a,
        obs_init_b,
        obs_step_1,
        cf_obs_inherited,
        cf_obs_2,
    )
    assert replay_engine.ground_truth_state() == branched.ground_truth_state()
    assert replay_engine.event_history() == branched.event_history()
    assert (
        replay_engine.participant_event_history()
        == branched.participant_event_history()
    )


def test_hidden_interventions_leave_no_delivery_or_sequence_gaps() -> None:
    """Verify hidden interventions leave zero gaps in participant sequences."""
    scenario = _build_test_scenario(initial_tokens=10.0)
    with_interventions = SimulationEngine(scenario, seed=7, run_id="r", branch_id="b")
    control = SimulationEngine(scenario, seed=7, run_id="r", branch_id="b")

    with_interventions.schedule_intervention(
        ScheduledIntervention(
            "hidden_1",
            tick=1,
            priority=1,
            changes=(AddResourceDelta("tokens", -1.0),),
        )
    )
    with_interventions.schedule_intervention(
        ScheduledIntervention(
            "hidden_2",
            tick=2,
            priority=1,
            changes=(SetComponentProperty("node_a", "rate", 5),),
        )
    )

    p_hidden = with_interventions.participant_interface()
    p_control = control.participant_interface()

    for eng_p in (p_hidden, p_control):
        eng_p.observe()
        eng_p.act(Action("node_c", "set_demand", {"demand": 2}))
        eng_p.step()
        eng_p.observe()
        eng_p.step()
        eng_p.observe()

    # Administrative histories differ (intervention events exist only in one).
    assert len(with_interventions.event_history()) == len(control.event_history()) + 2

    # Participant-visible event IDs, sequence numbers, delivery IDs, and
    # observation IDs match identically with zero gaps.
    hidden_p_events = with_interventions.participant_event_history()
    control_p_events = control.participant_event_history()
    assert [ev.sequence_number for ev in hidden_p_events] == [
        ev.sequence_number for ev in control_p_events
    ]
    assert [ev.event_id for ev in hidden_p_events] == [
        ev.event_id for ev in control_p_events
    ]
    assert [ev.event_type for ev in hidden_p_events] == [
        ev.event_type for ev in control_p_events
    ]
    hidden_deliveries = [
        (ev.data["delivery_id"], ev.data["observation_id"])
        for ev in hidden_p_events
        if ev.event_type is EventType.OBSERVATION_DELIVERED
    ]
    control_deliveries = [
        (ev.data["delivery_id"], ev.data["observation_id"])
        for ev in control_p_events
        if ev.event_type is EventType.OBSERVATION_DELIVERED
    ]
    assert hidden_deliveries == control_deliveries


def test_participant_action_permissions_and_opaque_identifiers() -> None:
    """Verify opaque action handles and pre-validation permission enforcement."""
    builder = ScenarioBuilder("perm_env", "1.0.0")
    builder.register_component(
        ComponentSpec(
            component_id="internal_reactor",
            component_type="secret_core",
            operating_state="active",
            properties={"enabled": True, "secret_temp": 500},
            supported_actions=("set_enabled", "overload"),
        )
    )
    builder.register_component(
        ComponentSpec(
            component_id="internal_shield",
            component_type="shield",
            operating_state="active",
            properties={"level": 3},
            supported_actions=("set_level",),
        )
    )
    builder.register_action_handler(
        "set_enabled",
        FunctionActionHandler(
            validator=lambda _s, a: (
                "enabled must be bool"
                if not isinstance(a.parameters.get("enabled"), bool)
                else None
            ),
            executor=lambda _c, a: [
                SetComponentProperty(
                    a.component_id,
                    "enabled",
                    a.parameters["enabled"],
                )
            ],
        ),
    )
    builder.register_action_handler(
        "overload",
        FunctionActionHandler(
            validator=lambda _s, _a: "overload forbidden internally",
            executor=lambda _c, _a: [],
        ),
    )
    builder.register_action_handler(
        "set_level",
        FunctionActionHandler(
            validator=lambda _s, _a: None,
            executor=lambda _c, _a: [],
        ),
    )
    builder.set_observation_spec(
        ObservationSpec(
            components={
                "internal_reactor": ComponentObservationSpec(
                    observable_properties=("enabled",),
                    expose_operating_state=True,
                    expose_supported_actions=True,
                    expose_component_id=True,
                    expose_component_type=False,
                    public_id="module_alpha",
                )
            },
            action_rejection_visibility=ActionRejectionVisibility.GENERIC,
        )
    )
    builder.set_action_permission_spec(
        ActionPermissionSpec(
            components={
                "internal_reactor": ComponentActionPermission(
                    allowed_actions=("set_enabled",),
                    public_id="module_alpha",
                )
            }
        )
    )

    engine = SimulationEngine(builder.build(), seed=1)
    participant = engine.participant_interface()

    obs = participant.observe()
    assert list(obs.components.keys()) == ["module_alpha"]
    module = obs.components["module_alpha"]
    assert module.component_id == "module_alpha"
    assert module.component_type is None
    assert module.supported_actions == ("set_enabled",)
    assert dict(module.properties) == {"enabled": True}

    # Permitted action via opaque public_id resolves to internal component.
    accepted = participant.act(
        Action("module_alpha", "set_enabled", {"enabled": False})
    )
    assert accepted.accepted is True
    assert (
        engine.ground_truth_state().components["internal_reactor"].properties["enabled"]
        is False
    )

    # Internal identifiers cannot bypass participant permissions.
    bypass_aliased = participant.act(
        Action("internal_reactor", "set_enabled", {"enabled": True})
    )
    bypass_unlisted = participant.act(
        Action("internal_shield", "set_level", {"level": 1})
    )
    unpermitted_action = participant.act(Action("module_alpha", "overload"))
    for rejected in (bypass_aliased, bypass_unlisted, unpermitted_action):
        assert rejected.accepted is False
        assert rejected.reason == "Action rejected."

    admin_rejections = [
        ev
        for ev in engine.event_history()
        if ev.event_type is EventType.ACTION_REJECTED
    ]
    assert len(admin_rejections) == 3
    assert all(
        ev.admin_data["rejection_category"] == "permission_denied"
        for ev in admin_rejections
    )
    assert (
        engine.ground_truth_state().components["internal_reactor"].properties["enabled"]
        is False
    )


def test_experience_identity_provenance_runs_branches_and_reset() -> None:
    """Verify run, branch, content_hash, observation_id, and delivery_id rules."""
    scenario = _build_test_scenario()
    engine_1 = SimulationEngine(scenario, seed=42)
    engine_2 = SimulationEngine(scenario, seed=42)

    obs_1 = engine_1.observe()
    obs_2 = engine_2.observe()
    assert engine_1.run_id != engine_2.run_id
    assert obs_1.content_hash == obs_2.content_hash
    assert obs_1.observation_id != obs_2.observation_id

    # Repeated delivery keeps observation_id and generates distinct delivery_ids.
    del_1 = engine_1.deliver_observation()
    del_2 = engine_1.deliver_observation()
    assert del_1.observation_id == obs_1.observation_id
    assert del_2.observation_id == obs_1.observation_id

    # Explicit new observation gets a fresh observation_id even with identical content.
    obs_new = engine_1.deliver_observation(new_observation=True)
    assert obs_new.content_hash == obs_1.content_hash
    assert obs_new.observation_id != obs_1.observation_id

    # Accepted no-op action (same demand=2) also mints a new observation_id.
    res = engine_1.act(Action("node_c", "set_demand", {"demand": 2}))
    assert res.accepted is True
    obs_after_act = engine_1.observe()
    assert obs_after_act.content_hash == obs_1.content_hash
    assert obs_after_act.observation_id != obs_new.observation_id

    # Branch preserves inherited observation_id and distinguishes new observations.
    branched = engine_1.branch("cf")
    assert branched.observe().observation_id == obs_after_act.observation_id
    assert branched.deliver_observation().observation_id == obs_after_act.observation_id

    obs_main_next = engine_1.step()
    obs_branch_next = branched.step()
    assert obs_main_next.content_hash == obs_branch_next.content_hash
    assert obs_main_next.observation_id != obs_branch_next.observation_id

    # Reset establishes a new run_id and distinct observation_id.
    prev_run_id = engine_1.run_id
    with pytest.raises(ValueError):
        engine_1.reset(42, run_id=prev_run_id)
    reset_obs = engine_1.reset(42)
    assert engine_1.run_id != prev_run_id
    assert reset_obs.content_hash == obs_1.content_hash
    assert reset_obs.observation_id != obs_1.observation_id


def test_checkpoint_and_replay_preserve_identity_sequences() -> None:
    """Verify checkpoint restore and experience replay preserve identity counters."""
    scenario = _build_test_scenario(fault_prob=0.1)
    engine = SimulationEngine(scenario, seed=17, run_id="seq-run", branch_id="main")
    engine.deliver_observation()
    engine.act(Action("node_c", "set_demand", {"demand": 3}))
    engine.deliver_observation()
    engine.step()
    cp = engine.checkpoint()

    # Continue original run.
    orig_del_1 = engine.deliver_observation()
    orig_step = engine.step()
    orig_del_2 = engine.deliver_observation(new_observation=True)
    orig_events = engine.event_history()
    orig_trace = engine.experience_trace()

    # Restored engine must continue with identical observation, delivery, and event IDs.
    restored = SimulationEngine(scenario, seed=0)
    restored.restore(cp)
    assert restored.deliver_observation() == orig_del_1
    assert restored.step() == orig_step
    assert restored.deliver_observation(new_observation=True) == orig_del_2
    assert restored.event_history() == orig_events

    # Experience replay must reproduce the exact same identity sequences.
    replayed = SimulationEngine(scenario, seed=0)
    replay_result = replayed.replay_experience(orig_trace)
    assert isinstance(replay_result.final_observation, Observation)
    assert replay_result.final_observation == engine.observe()
    assert replayed.event_history() == orig_events
    assert replayed.participant_event_history() == engine.participant_event_history()
