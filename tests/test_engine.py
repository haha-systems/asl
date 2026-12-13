"""Tests for the common deterministic simulation engine."""

import math
import random
from collections.abc import Sequence
from dataclasses import FrozenInstanceError

import pytest

from asl.engine import (
    Action,
    ActionContext,
    ActionRecord,
    AddComponentPropertyDelta,
    AddResourceDelta,
    ComponentObservationSpec,
    ComponentSpec,
    ConflictingStateChangeError,
    ConflictPolicy,
    Connection,
    FunctionActionHandler,
    FunctionRule,
    ObservationSpec,
    ParticipantInterface,
    PropertyValue,
    ReplayError,
    ResourceSpec,
    RuleContext,
    ScenarioBuilder,
    ScenarioConfigurationError,
    ScenarioDefinition,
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
    time_step: float = 0.5,
    fault_prob: float = 0.0,
    initial_tokens: float = 5.0,
    reverse_registration: bool = False,
    conflict_policy: ConflictPolicy = ConflictPolicy.REJECT,
) -> ScenarioDefinition:
    """Build a minimal three-component, one-resource scenario for engine tests."""
    builder = ScenarioBuilder(time_step=time_step, conflict_policy=conflict_policy)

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
        ScenarioBuilder(time_step=0.0)

    with pytest.raises(ScenarioConfigurationError):
        ScenarioBuilder(time_step=True)  # type: ignore[arg-type]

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

    dup_comp_builder = ScenarioBuilder()
    comp = ComponentSpec("c1", "t", "on")
    dup_comp_builder.register_component(comp)
    with pytest.raises(ScenarioConfigurationError):
        dup_comp_builder.register_component(comp)

    dup_res_builder = ScenarioBuilder()
    res = ResourceSpec("r1", 1.0)
    dup_res_builder.register_resource(res)
    with pytest.raises(ScenarioConfigurationError):
        dup_res_builder.register_resource(res)

    bad_conn_builder = ScenarioBuilder()
    bad_conn_builder.register_component(comp)
    bad_conn_builder.register_connection(Connection("c1", "missing"))
    with pytest.raises(ScenarioConfigurationError):
        bad_conn_builder.build()

    bad_obs_builder = ScenarioBuilder()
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

    builder = ScenarioBuilder(time_step=0.25)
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
        assert obs_a == obs_b
        assert engine_a.ground_truth_state() == engine_b.ground_truth_state()

    # Different seeds produce distinct stochastic trajectories.
    diverged = False
    for other_seed in range(1, 20):
        other = SimulationEngine(_build_test_scenario(fault_prob=0.5), seed=other_seed)
        baseline = SimulationEngine(_build_test_scenario(fault_prob=0.5), seed=0)
        for _ in range(5):
            if other.step() != baseline.step():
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

    final_truth = engine.ground_truth_state()
    final_obs = engine.observe()
    history = engine.action_history()
    assert len(history) == 4
    assert final_truth.tick == 3

    # Reset restores tick 0 and clears history.
    reset_obs = engine.reset(99)
    assert reset_obs.tick == 0
    assert reset_obs.elapsed_time == 0.0
    assert engine.action_history() == ()

    replay_engine = SimulationEngine(scenario, seed=0)
    replayed_obs = replay_engine.replay(seed=99, action_history=history, total_ticks=3)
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
    agree_builder = ScenarioBuilder(conflict_policy=ConflictPolicy.REJECT)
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
    bool_int_builder = ScenarioBuilder(conflict_policy=ConflictPolicy.REJECT)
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
    mixed_builder = ScenarioBuilder(conflict_policy=ConflictPolicy.REJECT)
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
    prio_builder = ScenarioBuilder(conflict_policy=ConflictPolicy.PRIORITY)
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
    tie_builder = ScenarioBuilder(conflict_policy=ConflictPolicy.PRIORITY)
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
    bad_change_builder = ScenarioBuilder()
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
