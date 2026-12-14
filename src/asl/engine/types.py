"""Core immutable data types for the common simulation engine."""

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType

from asl.engine.errors import ScenarioConfigurationError

type PropertyValue = bool | int | float | str

_EMPTY_PROPERTIES: Mapping[str, PropertyValue] = MappingProxyType({})
_EMPTY_COMPONENT_OBSERVATIONS: Mapping[str, "ComponentObservationSpec"] = (
    MappingProxyType({})
)
_EMPTY_COMPONENT_PERMISSIONS: Mapping[str, "ComponentActionPermission"] = (
    MappingProxyType({})
)


class ActionRejectionVisibility(Enum):
    """Controls how action rejection reasons appear to participants."""

    NONE = "none"
    GENERIC = "generic"
    DETAILED = "detailed"


def encode_property_value(value: PropertyValue) -> list[object]:
    """Encode a PropertyValue with its runtime type for unambiguous hashing."""
    normalized: PropertyValue = value
    if isinstance(value, float) and value == 0.0:
        normalized = 0.0
    return [type(value).__name__, normalized]


def compute_canonical_digest(prefix: str, payload: object) -> str:
    """Compute a prefixed SHA-256 hex digest from a JSON-serializable payload."""
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    return f"{prefix}:{digest}"


def validate_identifier(
    value: object,
    label: str,
    *,
    error_cls: type[Exception] = ValueError,
) -> str:
    """Validate that a value is a non-empty string identifier."""
    if not isinstance(value, str) or not value.strip():
        raise error_cls(f"{label} must be a non-empty string.")
    return value


def validate_property_value(
    value: object,
    label: str,
    *,
    error_cls: type[Exception] = ValueError,
) -> PropertyValue:
    """Validate that a value is a boolean, finite number, or string."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise error_cls(f"{label} must be a finite float.")
        return value
    if isinstance(value, str):
        return value
    raise error_cls(
        f"{label} must be bool, int, finite float, or str; got {type(value).__name__}."
    )


def validate_finite_number(
    value: object,
    label: str,
    *,
    error_cls: type[Exception] = ValueError,
) -> float:
    """Validate that a value is a finite int or float and exclude bool."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise error_cls(f"{label} must be an int or float, not {type(value).__name__}.")
    numeric_value = float(value)
    if not math.isfinite(numeric_value):
        raise error_cls(f"{label} must be finite.")
    return numeric_value


def validate_seed(
    seed: object,
    *,
    error_cls: type[Exception] = ValueError,
) -> int:
    """Validate that a simulation seed is an integer and not a bool."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise error_cls(f"seed must be an int, not {type(seed).__name__}.")
    return seed


def freeze_property_map(
    values: Mapping[str, PropertyValue],
    label: str,
    *,
    error_cls: type[Exception] = ValueError,
) -> Mapping[str, PropertyValue]:
    """Validate and copy a property mapping into a sorted read-only proxy."""
    if not isinstance(values, Mapping):
        raise error_cls(f"{label} must be a mapping.")
    frozen: dict[str, PropertyValue] = {}
    for key in sorted(values.keys(), key=str):
        validated_key = validate_identifier(key, f"{label} key", error_cls=error_cls)
        validated_value = validate_property_value(
            values[key],
            f"{label}[{validated_key!r}]",
            error_cls=error_cls,
        )
        frozen[validated_key] = validated_value
    return MappingProxyType(frozen)


def freeze_string_tuple(
    values: Sequence[str],
    label: str,
    *,
    error_cls: type[Exception] = ValueError,
) -> tuple[str, ...]:
    """Validate, deduplicate, and sort a sequence of string identifiers."""
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise error_cls(f"{label} must be a sequence of strings.")
    unique: set[str] = set()
    for item in values:
        unique.add(validate_identifier(item, f"{label} item", error_cls=error_cls))
    return tuple(sorted(unique))


@dataclass(frozen=True, slots=True)
class ComponentSpec:
    """Initial configuration for one component in a scenario."""

    component_id: str
    component_type: str
    operating_state: str
    properties: Mapping[str, PropertyValue] = field(
        default_factory=lambda: _EMPTY_PROPERTIES
    )
    internal_state: Mapping[str, PropertyValue] = field(
        default_factory=lambda: _EMPTY_PROPERTIES
    )
    supported_actions: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate identifiers and freeze mutable mappings."""
        object.__setattr__(
            self,
            "component_id",
            validate_identifier(
                self.component_id,
                "component_id",
                error_cls=ScenarioConfigurationError,
            ),
        )
        object.__setattr__(
            self,
            "component_type",
            validate_identifier(
                self.component_type,
                "component_type",
                error_cls=ScenarioConfigurationError,
            ),
        )
        object.__setattr__(
            self,
            "operating_state",
            validate_identifier(
                self.operating_state,
                "operating_state",
                error_cls=ScenarioConfigurationError,
            ),
        )
        object.__setattr__(
            self,
            "properties",
            freeze_property_map(
                self.properties,
                "properties",
                error_cls=ScenarioConfigurationError,
            ),
        )
        object.__setattr__(
            self,
            "internal_state",
            freeze_property_map(
                self.internal_state,
                "internal_state",
                error_cls=ScenarioConfigurationError,
            ),
        )
        object.__setattr__(
            self,
            "supported_actions",
            freeze_string_tuple(
                self.supported_actions,
                "supported_actions",
                error_cls=ScenarioConfigurationError,
            ),
        )


@dataclass(frozen=True, slots=True)
class ComponentState:
    """Immutable snapshot of one component at a simulation tick."""

    component_id: str
    component_type: str
    operating_state: str
    properties: Mapping[str, PropertyValue]
    internal_state: Mapping[str, PropertyValue]
    supported_actions: tuple[str, ...]

    def __post_init__(self) -> None:
        """Freeze properties and internal state mappings."""
        object.__setattr__(
            self,
            "properties",
            freeze_property_map(self.properties, "properties"),
        )
        object.__setattr__(
            self,
            "internal_state",
            freeze_property_map(self.internal_state, "internal_state"),
        )
        object.__setattr__(
            self,
            "supported_actions",
            freeze_string_tuple(self.supported_actions, "supported_actions"),
        )


@dataclass(frozen=True, slots=True)
class ResourceSpec:
    """Initial configuration and optional bounds for one simulation resource."""

    resource_id: str
    initial_quantity: float
    min_quantity: float | None = None
    max_quantity: float | None = None

    def __post_init__(self) -> None:
        """Validate resource identifiers, numbers, and quantity bounds."""
        object.__setattr__(
            self,
            "resource_id",
            validate_identifier(
                self.resource_id,
                "resource_id",
                error_cls=ScenarioConfigurationError,
            ),
        )
        initial = validate_finite_number(
            self.initial_quantity,
            "initial_quantity",
            error_cls=ScenarioConfigurationError,
        )
        object.__setattr__(self, "initial_quantity", initial)

        minimum: float | None = None
        if self.min_quantity is not None:
            minimum = validate_finite_number(
                self.min_quantity,
                "min_quantity",
                error_cls=ScenarioConfigurationError,
            )
            object.__setattr__(self, "min_quantity", minimum)

        maximum: float | None = None
        if self.max_quantity is not None:
            maximum = validate_finite_number(
                self.max_quantity,
                "max_quantity",
                error_cls=ScenarioConfigurationError,
            )
            object.__setattr__(self, "max_quantity", maximum)

        if minimum is not None and maximum is not None and minimum > maximum:
            raise ScenarioConfigurationError(
                "min_quantity must be less than or equal to max_quantity."
            )
        if minimum is not None and initial < minimum:
            raise ScenarioConfigurationError(
                "initial_quantity must be greater than or equal to min_quantity."
            )
        if maximum is not None and initial > maximum:
            raise ScenarioConfigurationError(
                "initial_quantity must be less than or equal to max_quantity."
            )


@dataclass(frozen=True, slots=True)
class Connection:
    """Directed connection between two components."""

    source_id: str
    target_id: str
    connection_type: str = "default"

    def __post_init__(self) -> None:
        """Validate connection identifiers."""
        object.__setattr__(
            self,
            "source_id",
            validate_identifier(
                self.source_id,
                "source_id",
                error_cls=ScenarioConfigurationError,
            ),
        )
        object.__setattr__(
            self,
            "target_id",
            validate_identifier(
                self.target_id,
                "target_id",
                error_cls=ScenarioConfigurationError,
            ),
        )
        object.__setattr__(
            self,
            "connection_type",
            validate_identifier(
                self.connection_type,
                "connection_type",
                error_cls=ScenarioConfigurationError,
            ),
        )


@dataclass(frozen=True, slots=True)
class StateSnapshot:
    """Complete immutable ground-truth state at one simulation tick."""

    tick: int
    elapsed_time: float
    components: Mapping[str, ComponentState]
    resources: Mapping[str, float]
    connections: tuple[Connection, ...]

    def __post_init__(self) -> None:
        """Freeze component and resource mappings in deterministic key order."""
        frozen_components = {
            cid: self.components[cid] for cid in sorted(self.components.keys())
        }
        object.__setattr__(self, "components", MappingProxyType(frozen_components))

        frozen_resources = {
            rid: float(self.resources[rid]) for rid in sorted(self.resources.keys())
        }
        object.__setattr__(self, "resources", MappingProxyType(frozen_resources))

        sorted_connections = tuple(
            sorted(
                self.connections,
                key=lambda conn: (
                    conn.source_id,
                    conn.target_id,
                    conn.connection_type,
                ),
            )
        )
        object.__setattr__(self, "connections", sorted_connections)

    def connected_sources(
        self,
        component_id: str,
        connection_type: str | None = None,
    ) -> tuple[str, ...]:
        """Return sorted source component identifiers connected to component_id."""
        sources = {
            conn.source_id
            for conn in self.connections
            if conn.target_id == component_id
            and (connection_type is None or conn.connection_type == connection_type)
        }
        return tuple(sorted(sources))

    def connected_targets(
        self,
        component_id: str,
        connection_type: str | None = None,
    ) -> tuple[str, ...]:
        """Return sorted target component identifiers connected from component_id."""
        targets = {
            conn.target_id
            for conn in self.connections
            if conn.source_id == component_id
            and (connection_type is None or conn.connection_type == connection_type)
        }
        return tuple(sorted(targets))


@dataclass(frozen=True, slots=True)
class Action:
    """Participant action targeting one component."""

    component_id: str
    action_name: str
    parameters: Mapping[str, PropertyValue] = field(
        default_factory=lambda: _EMPTY_PROPERTIES
    )

    def __post_init__(self) -> None:
        """Validate action identifiers and freeze parameter values."""
        object.__setattr__(
            self,
            "component_id",
            validate_identifier(self.component_id, "component_id"),
        )
        object.__setattr__(
            self,
            "action_name",
            validate_identifier(self.action_name, "action_name"),
        )
        object.__setattr__(
            self,
            "parameters",
            freeze_property_map(self.parameters, "parameters"),
        )


@dataclass(frozen=True, slots=True)
class ActionResult:
    """Outcome of submitting an action to the simulation engine."""

    accepted: bool
    tick: int
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class ActionRecord:
    """Recorded accepted action paired with its execution tick."""

    tick: int
    action: Action


@dataclass(frozen=True, slots=True)
class ComponentActionPermission:
    """Participant action permissions and optional opaque handle for one component."""

    allowed_actions: tuple[str, ...] = ()
    public_id: str | None = None

    def __post_init__(self) -> None:
        """Validate and sort permitted action names and optional public handle."""
        object.__setattr__(
            self,
            "allowed_actions",
            freeze_string_tuple(
                self.allowed_actions,
                "allowed_actions",
                error_cls=ScenarioConfigurationError,
            ),
        )
        if self.public_id is not None:
            object.__setattr__(
                self,
                "public_id",
                validate_identifier(
                    self.public_id,
                    "public_id",
                    error_cls=ScenarioConfigurationError,
                ),
            )


@dataclass(frozen=True, slots=True)
class ActionPermissionSpec:
    """Scenario rules that define which components and actions participants access."""

    components: Mapping[str, ComponentActionPermission] = field(
        default_factory=lambda: _EMPTY_COMPONENT_PERMISSIONS
    )

    def __post_init__(self) -> None:
        """Validate and freeze participant action permission rules."""
        if not isinstance(self.components, Mapping):
            raise ScenarioConfigurationError("components must be a mapping.")
        frozen: dict[str, ComponentActionPermission] = {}
        for component_id in sorted(self.components.keys(), key=str):
            valid_id = validate_identifier(
                component_id,
                "permission component_id",
                error_cls=ScenarioConfigurationError,
            )
            perm = self.components[component_id]
            if not isinstance(perm, ComponentActionPermission):
                raise ScenarioConfigurationError(
                    "Each permission entry must be a ComponentActionPermission."
                )
            frozen[valid_id] = perm
        object.__setattr__(self, "components", MappingProxyType(frozen))


@dataclass(frozen=True, slots=True)
class ComponentObservationSpec:
    """Observation visibility rules for one component."""

    observable_properties: tuple[str, ...] = ()
    expose_operating_state: bool = True
    expose_supported_actions: bool = True
    expose_component_id: bool = True
    expose_component_type: bool = True
    public_id: str | None = None

    def __post_init__(self) -> None:
        """Validate visibility flags, public handle, and property names."""
        for flag_name in (
            "expose_operating_state",
            "expose_supported_actions",
            "expose_component_id",
            "expose_component_type",
        ):
            if not isinstance(getattr(self, flag_name), bool):
                raise ScenarioConfigurationError(f"{flag_name} must be a bool.")
        if self.public_id is not None:
            object.__setattr__(
                self,
                "public_id",
                validate_identifier(
                    self.public_id,
                    "public_id",
                    error_cls=ScenarioConfigurationError,
                ),
            )
        object.__setattr__(
            self,
            "observable_properties",
            freeze_string_tuple(
                self.observable_properties,
                "observable_properties",
                error_cls=ScenarioConfigurationError,
            ),
        )


@dataclass(frozen=True, slots=True)
class ObservationSpec:
    """Scenario rules that define what participants can observe."""

    components: Mapping[str, ComponentObservationSpec] = field(
        default_factory=lambda: _EMPTY_COMPONENT_OBSERVATIONS
    )
    observable_resources: tuple[str, ...] = ()
    expose_resources: bool = True
    action_rejection_visibility: ActionRejectionVisibility = (
        ActionRejectionVisibility.GENERIC
    )

    def __post_init__(self) -> None:
        """Validate and freeze component and resource visibility rules."""
        if not isinstance(self.expose_resources, bool):
            raise ScenarioConfigurationError("expose_resources must be a bool.")
        if not isinstance(
            self.action_rejection_visibility,
            ActionRejectionVisibility,
        ):
            raise ScenarioConfigurationError(
                "action_rejection_visibility must be an ActionRejectionVisibility."
            )
        if not isinstance(self.components, Mapping):
            raise ScenarioConfigurationError("components must be a mapping.")
        frozen: dict[str, ComponentObservationSpec] = {}
        for component_id in sorted(self.components.keys(), key=str):
            valid_id = validate_identifier(
                component_id,
                "observation component_id",
                error_cls=ScenarioConfigurationError,
            )
            spec = self.components[component_id]
            if not isinstance(spec, ComponentObservationSpec):
                raise ScenarioConfigurationError(
                    "Each observation entry must be a ComponentObservationSpec."
                )
            frozen[valid_id] = spec
        object.__setattr__(self, "components", MappingProxyType(frozen))
        object.__setattr__(
            self,
            "observable_resources",
            freeze_string_tuple(
                self.observable_resources,
                "observable_resources",
                error_cls=ScenarioConfigurationError,
            ),
        )


@dataclass(frozen=True, slots=True)
class ComponentObservation:
    """Read-only observation of one component exposed to participants."""

    component_id: str | None
    component_type: str | None
    operating_state: str | None
    properties: Mapping[str, PropertyValue]
    supported_actions: tuple[str, ...]

    def __post_init__(self) -> None:
        """Freeze observed component properties."""
        object.__setattr__(
            self,
            "properties",
            freeze_property_map(self.properties, "properties"),
        )


@dataclass(frozen=True, slots=True)
class Observation:
    """Read-only observation snapshot exposed to participants."""

    tick: int
    elapsed_time: float
    components: Mapping[str, ComponentObservation]
    resources: Mapping[str, float]
    observation_id: str = ""
    content_hash: str = field(init=False)

    def __post_init__(self) -> None:
        """Freeze observed mappings and compute content_hash and observation_id."""
        frozen_components = {
            cid: self.components[cid] for cid in sorted(self.components.keys())
        }
        object.__setattr__(self, "components", MappingProxyType(frozen_components))

        frozen_resources = {
            rid: (
                0.0 if float(self.resources[rid]) == 0.0 else float(self.resources[rid])
            )
            for rid in sorted(self.resources.keys())
        }
        object.__setattr__(self, "resources", MappingProxyType(frozen_resources))

        normalized_elapsed = (
            0.0 if float(self.elapsed_time) == 0.0 else float(self.elapsed_time)
        )
        payload = {
            "tick": self.tick,
            "elapsed_time": normalized_elapsed,
            "components": [
                {
                    "key": key,
                    "component_id": comp.component_id,
                    "component_type": comp.component_type,
                    "operating_state": comp.operating_state,
                    "properties": [
                        [prop_name, encode_property_value(prop_val)]
                        for prop_name, prop_val in comp.properties.items()
                    ],
                    "supported_actions": list(comp.supported_actions),
                }
                for key, comp in frozen_components.items()
            ],
            "resources": [[rid, qty] for rid, qty in frozen_resources.items()],
        }
        digest = compute_canonical_digest("content", payload)
        object.__setattr__(self, "content_hash", digest)
        if self.observation_id == "":
            object.__setattr__(self, "observation_id", digest)
        else:
            object.__setattr__(
                self,
                "observation_id",
                validate_identifier(self.observation_id, "observation_id"),
            )
