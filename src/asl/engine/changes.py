"""State change proposals and deterministic conflict resolution."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum

from asl.engine.errors import ConflictingStateChangeError, StateChangeError
from asl.engine.types import (
    ComponentState,
    PropertyValue,
    ResourceSpec,
    StateSnapshot,
    validate_finite_number,
    validate_identifier,
    validate_property_value,
)


def _validate_delta(value: object, label: str) -> int | float:
    """Validate that a delta is a finite int or float and exclude bool."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise StateChangeError(
            f"{label} must be an int or float, not {type(value).__name__}."
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise StateChangeError(f"{label} must be finite.")
    return value


@dataclass(frozen=True, slots=True)
class SetComponentProperty:
    """Set one component property to an absolute value."""

    component_id: str
    property_name: str
    value: PropertyValue

    def __post_init__(self) -> None:
        """Validate target identifiers and property value."""
        object.__setattr__(
            self,
            "component_id",
            validate_identifier(
                self.component_id,
                "component_id",
                error_cls=StateChangeError,
            ),
        )
        object.__setattr__(
            self,
            "property_name",
            validate_identifier(
                self.property_name,
                "property_name",
                error_cls=StateChangeError,
            ),
        )
        object.__setattr__(
            self,
            "value",
            validate_property_value(
                self.value,
                "value",
                error_cls=StateChangeError,
            ),
        )


@dataclass(frozen=True, slots=True)
class AddComponentPropertyDelta:
    """Add a numeric delta to an existing numeric component property."""

    component_id: str
    property_name: str
    delta: int | float

    def __post_init__(self) -> None:
        """Validate target identifiers and numeric delta."""
        object.__setattr__(
            self,
            "component_id",
            validate_identifier(
                self.component_id,
                "component_id",
                error_cls=StateChangeError,
            ),
        )
        object.__setattr__(
            self,
            "property_name",
            validate_identifier(
                self.property_name,
                "property_name",
                error_cls=StateChangeError,
            ),
        )
        object.__setattr__(
            self,
            "delta",
            _validate_delta(self.delta, "delta"),
        )


@dataclass(frozen=True, slots=True)
class SetInternalState:
    """Set one component internal state entry to an absolute value."""

    component_id: str
    key: str
    value: PropertyValue

    def __post_init__(self) -> None:
        """Validate target identifiers and internal state value."""
        object.__setattr__(
            self,
            "component_id",
            validate_identifier(
                self.component_id,
                "component_id",
                error_cls=StateChangeError,
            ),
        )
        object.__setattr__(
            self,
            "key",
            validate_identifier(self.key, "key", error_cls=StateChangeError),
        )
        object.__setattr__(
            self,
            "value",
            validate_property_value(
                self.value,
                "value",
                error_cls=StateChangeError,
            ),
        )


@dataclass(frozen=True, slots=True)
class AddInternalStateDelta:
    """Add a numeric delta to an existing numeric internal state entry."""

    component_id: str
    key: str
    delta: int | float

    def __post_init__(self) -> None:
        """Validate target identifiers and numeric delta."""
        object.__setattr__(
            self,
            "component_id",
            validate_identifier(
                self.component_id,
                "component_id",
                error_cls=StateChangeError,
            ),
        )
        object.__setattr__(
            self,
            "key",
            validate_identifier(self.key, "key", error_cls=StateChangeError),
        )
        object.__setattr__(
            self,
            "delta",
            _validate_delta(self.delta, "delta"),
        )


@dataclass(frozen=True, slots=True)
class SetOperatingState:
    """Set the operating state of one component."""

    component_id: str
    operating_state: str

    def __post_init__(self) -> None:
        """Validate component identifier and operating state string."""
        object.__setattr__(
            self,
            "component_id",
            validate_identifier(
                self.component_id,
                "component_id",
                error_cls=StateChangeError,
            ),
        )
        object.__setattr__(
            self,
            "operating_state",
            validate_identifier(
                self.operating_state,
                "operating_state",
                error_cls=StateChangeError,
            ),
        )


@dataclass(frozen=True, slots=True)
class AddResourceDelta:
    """Add a numeric delta to one resource quantity."""

    resource_id: str
    delta: int | float

    def __post_init__(self) -> None:
        """Validate resource identifier and numeric delta."""
        object.__setattr__(
            self,
            "resource_id",
            validate_identifier(
                self.resource_id,
                "resource_id",
                error_cls=StateChangeError,
            ),
        )
        object.__setattr__(
            self,
            "delta",
            _validate_delta(self.delta, "delta"),
        )


@dataclass(frozen=True, slots=True)
class SetResourceQuantity:
    """Set one resource quantity to an absolute numeric value."""

    resource_id: str
    quantity: int | float

    def __post_init__(self) -> None:
        """Validate resource identifier and finite numeric quantity."""
        object.__setattr__(
            self,
            "resource_id",
            validate_identifier(
                self.resource_id,
                "resource_id",
                error_cls=StateChangeError,
            ),
        )
        object.__setattr__(
            self,
            "quantity",
            validate_finite_number(
                self.quantity,
                "quantity",
                error_cls=StateChangeError,
            ),
        )


type StateChange = (
    SetComponentProperty
    | AddComponentPropertyDelta
    | SetInternalState
    | AddInternalStateDelta
    | SetOperatingState
    | AddResourceDelta
    | SetResourceQuantity
)


class ConflictPolicy(Enum):
    """Policy that defines how the engine resolves conflicting state changes."""

    REJECT = "reject"
    PRIORITY = "priority"


@dataclass(frozen=True, slots=True)
class ProposedChange:
    """State change paired with source priority and ordering metadata."""

    change: StateChange
    priority: int
    source_id: str
    proposal_index: int


def _target_key(change: StateChange) -> tuple[str, ...]:
    """Return the canonical target key for a state change."""
    match change:
        case SetOperatingState(component_id=component_id):
            return ("operating_state", component_id)
        case (
            SetComponentProperty(
                component_id=component_id,
                property_name=property_name,
            )
            | AddComponentPropertyDelta(
                component_id=component_id,
                property_name=property_name,
            )
        ):
            return ("property", component_id, property_name)
        case SetInternalState(component_id=component_id, key=key) | (
            AddInternalStateDelta(component_id=component_id, key=key)
        ):
            return ("internal_state", component_id, key)
        case (
            AddResourceDelta(resource_id=resource_id)
            | SetResourceQuantity(resource_id=resource_id)
        ):
            return ("resource", resource_id)


def _validate_target(state: StateSnapshot, change: StateChange) -> None:
    """Verify that the state change refers to a valid target in state."""
    match change:
        case (
            SetOperatingState(component_id=component_id)
            | SetComponentProperty(component_id=component_id)
            | SetInternalState(component_id=component_id)
        ):
            if component_id not in state.components:
                raise StateChangeError(f"Unknown component {component_id!r}.")
        case AddComponentPropertyDelta(
            component_id=component_id,
            property_name=property_name,
        ):
            if component_id not in state.components:
                raise StateChangeError(f"Unknown component {component_id!r}.")
            properties = state.components[component_id].properties
            if property_name not in properties:
                raise StateChangeError(
                    f"Unknown property {property_name!r} on component {component_id!r}."
                )
            current = properties[property_name]
            if isinstance(current, bool) or not isinstance(current, (int, float)):
                raise StateChangeError(
                    f"Property {property_name!r} on component {component_id!r} "
                    "is not numeric."
                )
        case AddInternalStateDelta(component_id=component_id, key=key):
            if component_id not in state.components:
                raise StateChangeError(f"Unknown component {component_id!r}.")
            internal = state.components[component_id].internal_state
            if key not in internal:
                raise StateChangeError(
                    f"Unknown internal state {key!r} on component {component_id!r}."
                )
            current = internal[key]
            if isinstance(current, bool) or not isinstance(current, (int, float)):
                raise StateChangeError(
                    f"Internal state {key!r} on component {component_id!r} "
                    "is not numeric."
                )
        case (
            AddResourceDelta(resource_id=resource_id)
            | SetResourceQuantity(resource_id=resource_id)
        ):
            if resource_id not in state.resources:
                raise StateChangeError(f"Unknown resource {resource_id!r}.")


def _is_add_change(change: StateChange) -> bool:
    """Return True when the state change is an additive delta."""
    return isinstance(
        change,
        (AddComponentPropertyDelta, AddInternalStateDelta, AddResourceDelta),
    )


def _change_set_value(change: StateChange) -> PropertyValue:
    """Return the absolute value from a Set* state change."""
    match change:
        case SetOperatingState(operating_state=operating_state):
            return operating_state
        case SetComponentProperty(value=value) | SetInternalState(value=value):
            return value
        case SetResourceQuantity(quantity=quantity):
            return float(quantity)
        case _:
            raise StateChangeError(
                f"Expected absolute Set* change, got {type(change).__name__}."
            )


def _change_delta(change: StateChange) -> int | float:
    """Return the numeric delta from an Add*Delta state change."""
    match change:
        case (
            AddComponentPropertyDelta(delta=delta)
            | AddInternalStateDelta(delta=delta)
            | AddResourceDelta(delta=delta)
        ):
            return delta
        case _:
            raise StateChangeError(
                f"Expected additive Add*Delta change, got {type(change).__name__}."
            )


def _values_equal(left: PropertyValue, right: PropertyValue) -> bool:
    """Compare two property values while keeping bool distinct from int and float."""
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, str) or isinstance(right, str):
        return isinstance(left, str) and isinstance(right, str) and left == right
    return left == right


def _clamp_resource(
    quantity: float,
    spec: ResourceSpec | None,
    resource_id: str,
) -> float:
    """Check finiteness and clamp resource quantity to optional bounds."""
    if not math.isfinite(quantity):
        raise StateChangeError(f"Resource {resource_id!r} became non-finite.")
    if spec is None:
        return quantity
    if spec.min_quantity is not None and quantity < spec.min_quantity:
        quantity = spec.min_quantity
    if spec.max_quantity is not None and quantity > spec.max_quantity:
        quantity = spec.max_quantity
    return quantity


def _apply_additive_group(
    state: StateSnapshot,
    resource_specs: Mapping[str, ResourceSpec],
    target: tuple[str, ...],
    proposals: list[ProposedChange],
) -> PropertyValue:
    """Sum a group of additive delta proposals in canonical order."""
    kind = target[0]
    if kind == "resource":
        resource_id = target[1]
        total = state.resources[resource_id]
        for proposal in proposals:
            total += float(_change_delta(proposal.change))
        return _clamp_resource(total, resource_specs.get(resource_id), resource_id)

    component_id = target[1]
    key = target[2]
    component = state.components[component_id]
    base_value = (
        component.properties[key]
        if kind == "property"
        else component.internal_state[key]
    )
    if isinstance(base_value, bool) or not isinstance(base_value, (int, float)):
        raise StateChangeError(
            f"Target {target!r} requires a numeric base value for delta addition."
        )

    all_ints = isinstance(base_value, int) and all(
        isinstance(_change_delta(p.change), int) for p in proposals
    )
    if all_ints:
        int_total = int(base_value)
        for proposal in proposals:
            int_total += int(_change_delta(proposal.change))
        return int_total

    float_total = float(base_value)
    for proposal in proposals:
        float_total += float(_change_delta(proposal.change))
    if not math.isfinite(float_total):
        raise StateChangeError(f"Numeric target {target!r} became non-finite.")
    return float_total


def _resolve_set_group(
    resource_specs: Mapping[str, ResourceSpec],
    target: tuple[str, ...],
    proposals: list[ProposedChange],
) -> PropertyValue | None:
    """Return the shared set value if all proposals agree, or None on conflict."""
    first_value = _change_set_value(proposals[0].change)
    if not all(
        _values_equal(first_value, _change_set_value(item.change))
        for item in proposals[1:]
    ):
        return None
    if target[0] == "resource":
        resource_id = target[1]
        if isinstance(first_value, bool) or not isinstance(first_value, (int, float)):
            raise StateChangeError("resource quantity must be numeric.")
        return _clamp_resource(
            float(first_value),
            resource_specs.get(resource_id),
            resource_id,
        )
    return first_value


def _resolve_target_proposals(
    state: StateSnapshot,
    resource_specs: Mapping[str, ResourceSpec],
    target: tuple[str, ...],
    proposals: list[ProposedChange],
    conflict_policy: ConflictPolicy,
) -> PropertyValue:
    """Resolve all proposals for one target into its next value."""
    ordered = sorted(
        proposals,
        key=lambda item: (item.priority, item.source_id, item.proposal_index),
    )
    sources = tuple(item.source_id for item in ordered)

    if all(_is_add_change(item.change) for item in ordered):
        return _apply_additive_group(state, resource_specs, target, ordered)

    if all(not _is_add_change(item.change) for item in ordered):
        resolved = _resolve_set_group(resource_specs, target, ordered)
        if resolved is not None:
            return resolved
        if conflict_policy is ConflictPolicy.REJECT:
            raise ConflictingStateChangeError(
                f"Conflicting Set changes on target {target!r}.",
                target=target,
                sources=sources,
            )

    elif conflict_policy is ConflictPolicy.REJECT:
        raise ConflictingStateChangeError(
            f"Mixed additive and absolute changes on target {target!r}.",
            target=target,
            sources=sources,
        )

    min_priority = min(item.priority for item in ordered)
    top = [item for item in ordered if item.priority == min_priority]
    if all(_is_add_change(item.change) for item in top):
        return _apply_additive_group(state, resource_specs, target, top)
    if all(not _is_add_change(item.change) for item in top):
        resolved = _resolve_set_group(resource_specs, target, top)
        if resolved is not None:
            return resolved
    raise ConflictingStateChangeError(
        f"Equal-priority conflict on target {target!r}.",
        target=target,
        sources=tuple(item.source_id for item in top),
    )


def resolve_and_apply_changes(
    state: StateSnapshot,
    resource_specs: Mapping[str, ResourceSpec],
    proposals: Sequence[ProposedChange],
    conflict_policy: ConflictPolicy,
    *,
    next_tick: int,
    next_elapsed_time: float,
) -> StateSnapshot:
    """Validate, resolve deterministically, and apply proposals to state."""
    grouped: dict[tuple[str, ...], list[ProposedChange]] = {}
    for proposal in proposals:
        _validate_target(state, proposal.change)
        key = _target_key(proposal.change)
        grouped.setdefault(key, []).append(proposal)

    next_operating: dict[str, str] = {
        cid: comp.operating_state for cid, comp in state.components.items()
    }
    next_properties: dict[str, dict[str, PropertyValue]] = {
        cid: dict(comp.properties) for cid, comp in state.components.items()
    }
    next_internal: dict[str, dict[str, PropertyValue]] = {
        cid: dict(comp.internal_state) for cid, comp in state.components.items()
    }
    next_resources: dict[str, float] = dict(state.resources)

    for target in sorted(grouped.keys()):
        resolved_value = _resolve_target_proposals(
            state,
            resource_specs,
            target,
            grouped[target],
            conflict_policy,
        )
        kind = target[0]
        if kind == "operating_state":
            if not isinstance(resolved_value, str):
                raise StateChangeError("operating_state must resolve to a string.")
            next_operating[target[1]] = resolved_value
        elif kind == "property":
            next_properties[target[1]][target[2]] = resolved_value
        elif kind == "internal_state":
            next_internal[target[1]][target[2]] = resolved_value
        elif kind == "resource":
            if isinstance(resolved_value, bool) or not isinstance(
                resolved_value, (int, float)
            ):
                raise StateChangeError("resource quantity must resolve to a float.")
            next_resources[target[1]] = float(resolved_value)

    next_components: dict[str, ComponentState] = {}
    for cid in sorted(state.components.keys()):
        prev = state.components[cid]
        next_components[cid] = ComponentState(
            component_id=prev.component_id,
            component_type=prev.component_type,
            operating_state=next_operating[cid],
            properties=next_properties[cid],
            internal_state=next_internal[cid],
            supported_actions=prev.supported_actions,
        )

    return StateSnapshot(
        tick=next_tick,
        elapsed_time=next_elapsed_time,
        components=next_components,
        resources=next_resources,
        connections=state.connections,
    )
