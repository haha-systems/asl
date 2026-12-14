"""Scenario definition and registration builder for the simulation engine."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from asl.engine.changes import ConflictPolicy
from asl.engine.errors import ScenarioConfigurationError
from asl.engine.rules import ActionHandler, SimulationRule
from asl.engine.types import (
    ActionPermissionSpec,
    ComponentSpec,
    Connection,
    ObservationSpec,
    ResourceSpec,
    compute_canonical_digest,
    encode_property_value,
    validate_finite_number,
    validate_identifier,
)

type ActionHandlerKey = tuple[str | None, str]

_EMPTY_HANDLERS: Mapping[ActionHandlerKey, ActionHandler] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class ScenarioDefinition:
    """Immutable, validated definition of a simulated environment.

    Rule callbacks and action handlers must be stateless functions of their
    context. All mutable simulation state resides inside SimulationEngine.
    Changes to rule or action handler behavior require a new scenario_version.
    """

    scenario_id: str
    scenario_version: str
    time_step: float
    components: Mapping[str, ComponentSpec]
    resources: Mapping[str, ResourceSpec]
    connections: tuple[Connection, ...]
    rules: tuple[SimulationRule, ...]
    action_handlers: Mapping[ActionHandlerKey, ActionHandler] = field(
        default_factory=lambda: _EMPTY_HANDLERS
    )
    observation_spec: ObservationSpec = field(default_factory=ObservationSpec)
    action_permission_spec: ActionPermissionSpec | None = None
    conflict_policy: ConflictPolicy = ConflictPolicy.REJECT
    compatibility_id: str = field(init=False)
    _permission_lookup: Mapping[str, tuple[str, tuple[str, ...]]] = field(
        init=False,
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        """Validate all scenario components, rules, permissions, and boundaries."""
        valid_scenario_id = validate_identifier(
            self.scenario_id,
            "scenario_id",
            error_cls=ScenarioConfigurationError,
        )
        valid_scenario_version = validate_identifier(
            self.scenario_version,
            "scenario_version",
            error_cls=ScenarioConfigurationError,
        )
        object.__setattr__(self, "scenario_id", valid_scenario_id)
        object.__setattr__(self, "scenario_version", valid_scenario_version)

        valid_step = validate_finite_number(
            self.time_step,
            "time_step",
            error_cls=ScenarioConfigurationError,
        )
        if valid_step <= 0.0:
            raise ScenarioConfigurationError("time_step must be greater than zero.")
        object.__setattr__(self, "time_step", valid_step)

        if not isinstance(self.conflict_policy, ConflictPolicy):
            raise ScenarioConfigurationError(
                "conflict_policy must be a ConflictPolicy."
            )

        if self.action_permission_spec is not None and not isinstance(
            self.action_permission_spec,
            ActionPermissionSpec,
        ):
            raise ScenarioConfigurationError(
                "action_permission_spec must be an ActionPermissionSpec or None."
            )

        frozen_components: dict[str, ComponentSpec] = {}
        for cid in sorted(self.components.keys()):
            spec = self.components[cid]
            if cid != spec.component_id:
                raise ScenarioConfigurationError(
                    f"Component key {cid!r} does not match {spec.component_id!r}."
                )
            frozen_components[cid] = spec
        object.__setattr__(self, "components", MappingProxyType(frozen_components))

        frozen_resources: dict[str, ResourceSpec] = {}
        for rid in sorted(self.resources.keys()):
            spec = self.resources[rid]
            if rid != spec.resource_id:
                raise ScenarioConfigurationError(
                    f"Resource key {rid!r} does not match {spec.resource_id!r}."
                )
            frozen_resources[rid] = spec
        object.__setattr__(self, "resources", MappingProxyType(frozen_resources))

        unique_connections: set[Connection] = set()
        for conn in self.connections:
            if conn.source_id not in frozen_components:
                raise ScenarioConfigurationError(
                    f"Connection source {conn.source_id!r} is not registered."
                )
            if conn.target_id not in frozen_components:
                raise ScenarioConfigurationError(
                    f"Connection target {conn.target_id!r} is not registered."
                )
            if conn in unique_connections:
                raise ScenarioConfigurationError(
                    f"Duplicate connection {conn.source_id!r} -> {conn.target_id!r} "
                    f"({conn.connection_type!r})."
                )
            unique_connections.add(conn)
        sorted_connections = tuple(
            sorted(
                unique_connections,
                key=lambda conn: (
                    conn.source_id,
                    conn.target_id,
                    conn.connection_type,
                ),
            )
        )
        object.__setattr__(self, "connections", sorted_connections)

        seen_rules: set[str] = set()
        validated_rules: list[SimulationRule] = []
        for rule in self.rules:
            rid = validate_identifier(
                rule.rule_id,
                "rule_id",
                error_cls=ScenarioConfigurationError,
            )
            if isinstance(rule.priority, bool) or not isinstance(rule.priority, int):
                raise ScenarioConfigurationError(
                    f"Rule {rid!r} priority must be an int."
                )
            if rid in seen_rules:
                raise ScenarioConfigurationError(f"Duplicate rule_id {rid!r}.")
            seen_rules.add(rid)
            validated_rules.append(rule)
        sorted_rules = tuple(
            sorted(validated_rules, key=lambda rule: (rule.priority, rule.rule_id))
        )
        object.__setattr__(self, "rules", sorted_rules)

        frozen_handlers: dict[ActionHandlerKey, ActionHandler] = {}
        for key in sorted(
            self.action_handlers.keys(),
            key=lambda item: (item[0] is not None, item[0] or "", item[1]),
        ):
            comp_type, action_name = key
            if comp_type is not None:
                validate_identifier(
                    comp_type,
                    "component_type",
                    error_cls=ScenarioConfigurationError,
                )
            validate_identifier(
                action_name,
                "action_name",
                error_cls=ScenarioConfigurationError,
            )
            frozen_handlers[key] = self.action_handlers[key]
        object.__setattr__(self, "action_handlers", MappingProxyType(frozen_handlers))

        seen_obs_public_ids: set[str] = set()
        for comp_id, comp_obs_spec in self.observation_spec.components.items():
            if comp_id not in frozen_components:
                raise ScenarioConfigurationError(
                    f"ObservationSpec references unknown component {comp_id!r}."
                )
            component = frozen_components[comp_id]
            for prop_name in comp_obs_spec.observable_properties:
                if prop_name not in component.properties:
                    raise ScenarioConfigurationError(
                        f"ObservationSpec property {prop_name!r} does not exist on "
                        f"component {comp_id!r}."
                    )
            visible_key = (
                comp_obs_spec.public_id
                if comp_obs_spec.public_id is not None
                else (comp_id if comp_obs_spec.expose_component_id else None)
            )
            if visible_key is not None:
                if visible_key in seen_obs_public_ids:
                    raise ScenarioConfigurationError(
                        f"Duplicate observable component key {visible_key!r}."
                    )
                seen_obs_public_ids.add(visible_key)

        for resource_id in self.observation_spec.observable_resources:
            if resource_id not in frozen_resources:
                raise ScenarioConfigurationError(
                    f"ObservationSpec references unknown resource {resource_id!r}."
                )

        permission_lookup: dict[str, tuple[str, tuple[str, ...]]] = {}
        if self.action_permission_spec is not None:
            for comp_id, perm in self.action_permission_spec.components.items():
                if comp_id not in frozen_components:
                    raise ScenarioConfigurationError(
                        f"ActionPermissionSpec references unknown component "
                        f"{comp_id!r}."
                    )
                component = frozen_components[comp_id]
                for action_name in perm.allowed_actions:
                    if action_name not in component.supported_actions:
                        raise ScenarioConfigurationError(
                            f"ActionPermissionSpec action {action_name!r} is not "
                            f"supported by component {comp_id!r}."
                        )
                public_key = perm.public_id if perm.public_id is not None else comp_id
                if public_key in permission_lookup:
                    raise ScenarioConfigurationError(
                        f"Duplicate participant action handle {public_key!r}."
                    )
                permission_lookup[public_key] = (comp_id, perm.allowed_actions)
        object.__setattr__(
            self,
            "_permission_lookup",
            MappingProxyType(permission_lookup),
        )

        def _norm_float(value: float | None) -> float | None:
            if value is None:
                return None
            return 0.0 if value == 0.0 else float(value)

        permission_payload: list[dict[str, object]] | None = None
        if self.action_permission_spec is not None:
            permission_payload = [
                {
                    "component_id": cid,
                    "public_id": perm.public_id,
                    "allowed_actions": list(perm.allowed_actions),
                }
                for cid, perm in self.action_permission_spec.components.items()
            ]

        payload = {
            "scenario_id": valid_scenario_id,
            "scenario_version": valid_scenario_version,
            "time_step": _norm_float(valid_step),
            "conflict_policy": self.conflict_policy.value,
            "components": [
                {
                    "component_id": comp.component_id,
                    "component_type": comp.component_type,
                    "operating_state": comp.operating_state,
                    "properties": [
                        [k, encode_property_value(v)]
                        for k, v in comp.properties.items()
                    ],
                    "internal_state": [
                        [k, encode_property_value(v)]
                        for k, v in comp.internal_state.items()
                    ],
                    "supported_actions": list(comp.supported_actions),
                }
                for comp in frozen_components.values()
            ],
            "resources": [
                {
                    "resource_id": res.resource_id,
                    "initial_quantity": _norm_float(res.initial_quantity),
                    "min_quantity": _norm_float(res.min_quantity),
                    "max_quantity": _norm_float(res.max_quantity),
                }
                for res in frozen_resources.values()
            ],
            "connections": [
                [conn.source_id, conn.target_id, conn.connection_type]
                for conn in sorted_connections
            ],
            "rules": [[rule.rule_id, rule.priority] for rule in sorted_rules],
            "action_handlers": [
                [comp_type, action_name] for comp_type, action_name in frozen_handlers
            ],
            "observation_spec": {
                "expose_resources": self.observation_spec.expose_resources,
                "action_rejection_visibility": (
                    self.observation_spec.action_rejection_visibility.value
                ),
                "observable_resources": list(
                    self.observation_spec.observable_resources
                ),
                "components": [
                    {
                        "component_id": cid,
                        "public_id": comp_obs.public_id,
                        "expose_component_id": comp_obs.expose_component_id,
                        "expose_component_type": comp_obs.expose_component_type,
                        "expose_operating_state": comp_obs.expose_operating_state,
                        "expose_supported_actions": comp_obs.expose_supported_actions,
                        "observable_properties": list(comp_obs.observable_properties),
                    }
                    for cid, comp_obs in self.observation_spec.components.items()
                ],
            },
            "action_permission_spec": permission_payload,
        }
        object.__setattr__(
            self,
            "compatibility_id",
            compute_canonical_digest("scenario", payload),
        )

    def resolve_action_permission(
        self,
        participant_component_id: str,
        action_name: str,
    ) -> tuple[str | None, str | None]:
        """Resolve a participant component handle and check action permission."""
        if self.action_permission_spec is None:
            return participant_component_id, None
        entry = self._permission_lookup.get(participant_component_id)
        if entry is None:
            return (
                None,
                "Participant is not permitted to address component "
                f"{participant_component_id!r}.",
            )
        internal_cid, allowed_actions = entry
        if action_name not in allowed_actions:
            return (
                None,
                f"Participant is not permitted to execute action {action_name!r} "
                f"on {participant_component_id!r} "
                f"(internal component {internal_cid!r}).",
            )
        return internal_cid, None


class ScenarioBuilder:
    """Mutable builder that registers scenario parts and creates a definition."""

    def __init__(
        self,
        scenario_id: str,
        scenario_version: str,
        time_step: float = 1.0,
        conflict_policy: ConflictPolicy = ConflictPolicy.REJECT,
    ) -> None:
        """Initialize an empty scenario builder with explicit ID and version."""
        valid_scenario_id = validate_identifier(
            scenario_id,
            "scenario_id",
            error_cls=ScenarioConfigurationError,
        )
        valid_scenario_version = validate_identifier(
            scenario_version,
            "scenario_version",
            error_cls=ScenarioConfigurationError,
        )
        valid_step = validate_finite_number(
            time_step,
            "time_step",
            error_cls=ScenarioConfigurationError,
        )
        if valid_step <= 0.0:
            raise ScenarioConfigurationError("time_step must be greater than zero.")
        if not isinstance(conflict_policy, ConflictPolicy):
            raise ScenarioConfigurationError(
                "conflict_policy must be a ConflictPolicy."
            )
        self._scenario_id: str = valid_scenario_id
        self._scenario_version: str = valid_scenario_version
        self._time_step: float = valid_step
        self._conflict_policy: ConflictPolicy = conflict_policy
        self._components: dict[str, ComponentSpec] = {}
        self._resources: dict[str, ResourceSpec] = {}
        self._connections: list[Connection] = []
        self._connection_set: set[Connection] = set()
        self._rules: dict[str, SimulationRule] = {}
        self._action_handlers: dict[ActionHandlerKey, ActionHandler] = {}
        self._observation_spec: ObservationSpec = ObservationSpec()
        self._action_permission_spec: ActionPermissionSpec | None = None

    def register_component(self, component: ComponentSpec) -> "ScenarioBuilder":
        """Register one component and reject duplicate identifiers."""
        if component.component_id in self._components:
            raise ScenarioConfigurationError(
                f"Component {component.component_id!r} is already registered."
            )
        self._components[component.component_id] = component
        return self

    def register_resource(self, resource: ResourceSpec) -> "ScenarioBuilder":
        """Register one resource and reject duplicate identifiers."""
        if resource.resource_id in self._resources:
            raise ScenarioConfigurationError(
                f"Resource {resource.resource_id!r} is already registered."
            )
        self._resources[resource.resource_id] = resource
        return self

    def register_connection(self, connection: Connection) -> "ScenarioBuilder":
        """Register one directed connection between components."""
        if connection in self._connection_set:
            raise ScenarioConfigurationError(
                f"Connection {connection.source_id!r} -> {connection.target_id!r} "
                f"({connection.connection_type!r}) is already registered."
            )
        self._connection_set.add(connection)
        self._connections.append(connection)
        return self

    def register_rule(self, rule: SimulationRule) -> "ScenarioBuilder":
        """Register one simulation rule and reject duplicate rule identifiers."""
        rule_id = validate_identifier(
            rule.rule_id,
            "rule_id",
            error_cls=ScenarioConfigurationError,
        )
        if isinstance(rule.priority, bool) or not isinstance(rule.priority, int):
            raise ScenarioConfigurationError(f"Rule {rule_id!r} priority must be int.")
        if rule_id in self._rules:
            raise ScenarioConfigurationError(f"Rule {rule_id!r} is already registered.")
        self._rules[rule_id] = rule
        return self

    def register_action_handler(
        self,
        action_name: str,
        handler: ActionHandler,
        *,
        component_type: str | None = None,
    ) -> "ScenarioBuilder":
        """Register an action handler for an action name and optional type."""
        valid_action = validate_identifier(
            action_name,
            "action_name",
            error_cls=ScenarioConfigurationError,
        )
        valid_type: str | None = None
        if component_type is not None:
            valid_type = validate_identifier(
                component_type,
                "component_type",
                error_cls=ScenarioConfigurationError,
            )
        key: ActionHandlerKey = (valid_type, valid_action)
        if key in self._action_handlers:
            raise ScenarioConfigurationError(
                f"Action handler for {key!r} is already registered."
            )
        self._action_handlers[key] = handler
        return self

    def set_observation_spec(
        self,
        observation_spec: ObservationSpec,
    ) -> "ScenarioBuilder":
        """Set the participant observation specification for the scenario."""
        self._observation_spec = observation_spec
        return self

    def set_action_permission_spec(
        self,
        action_permission_spec: ActionPermissionSpec,
    ) -> "ScenarioBuilder":
        """Set the participant action permission specification."""
        self._action_permission_spec = action_permission_spec
        return self

    def build(self) -> ScenarioDefinition:
        """Build and validate the immutable ScenarioDefinition."""
        return ScenarioDefinition(
            scenario_id=self._scenario_id,
            scenario_version=self._scenario_version,
            time_step=self._time_step,
            components=self._components,
            resources=self._resources,
            connections=tuple(self._connections),
            rules=tuple(self._rules.values()),
            action_handlers=self._action_handlers,
            observation_spec=self._observation_spec,
            action_permission_spec=self._action_permission_spec,
            conflict_policy=self._conflict_policy,
        )
