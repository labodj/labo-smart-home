"""Typed configuration models for the LSH stack composer."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, TypeAlias

JsonObject: TypeAlias = dict[str, object]
ContextTarget: TypeAlias = Literal["none", "flow", "global"]
MqttCodec: TypeAlias = Literal["auto", "json", "msgpack"]
ClickType: TypeAlias = Literal["long", "super_long"]
ActuatorRef: TypeAlias = str | int
DefineValue: TypeAlias = bool | int | str


@dataclass(frozen=True)
class CoreSettings:
    """How the composer obtains the controller contract from ``lsh-core``."""

    devices: Path
    tool: Path | None = None
    selected_devices: tuple[str, ...] = ()
    tool_project: Path | None = None


@dataclass(frozen=True)
class MqttSettings:
    """MQTT-facing settings shared by bridge, coordinator and Node-RED."""

    codec: MqttCodec = "json"
    lsh_base_path: str = "LSH/"
    homie_base_path: str = "homie/5/"
    service_topic: str = "LSH/Node-RED/SRV"


@dataclass(frozen=True)
class CoordinatorSettings:
    """Runtime options consumed by the standalone coordinator and Node-RED wrapper."""

    other_devices_prefix: str = "other_devices"
    click_timeout: float = 2.0
    click_cleanup_interval: float = 30.0
    watchdog_interval: float = 60.0
    interrogate_threshold: float = 120.0
    ping_timeout: float = 3.0
    initial_state_timeout: float = 2.0
    other_actors_topic: str | None = None


@dataclass(frozen=True)
class NodeRedSettings:
    """Node-RED editor fields that are not part of the coordinator core model."""

    expose_state_context: ContextTarget = "global"
    expose_state_key: str = "lsh_state"
    export_topics: ContextTarget = "flow"
    export_topics_key: str = "lsh_topics"
    expose_config_context: ContextTarget = "global"
    expose_config_key: str = "lsh_config"
    other_actors_context: Literal["flow", "global"] = "global"


@dataclass(frozen=True)
class BridgeProfileSettings:
    """One stack-wide bridge firmware flavor exposed as a PlatformIO environment."""

    name: str
    base_env: str
    default: bool = False
    ota: bool = True


@dataclass(frozen=True)
class CoreProfileSettings:
    """One controller firmware flavor generated for every selected core device."""

    name: str
    base_env: str
    default: bool = False
    project_envs: dict[str, str] | None = None


DEFAULT_CORE_PROFILES = (
    CoreProfileSettings("release", "common_release", default=True),
    CoreProfileSettings("debug", "common_debug"),
)
DEFAULT_BRIDGE_PROFILES = (
    BridgeProfileSettings("release", "lsh_bridge_release", default=True),
    BridgeProfileSettings("debug", "lsh_bridge_debug"),
)


@dataclass(frozen=True)
class PlatformioSettings:
    """How generated PlatformIO fragments plug into consumer firmware projects."""

    core_project: Path | None = None
    bridge_project: Path | None = None
    core_extra_script: Path | None = None
    core_profiles: tuple[CoreProfileSettings, ...] = ()
    core_env_prefix: str = "core"
    bridge_env_prefix: str = "bridge"
    bridge_profiles: tuple[BridgeProfileSettings, ...] = ()

    @property
    def uses_project_envs(self) -> bool:
        """A hand-written Core project owns its environments and build hooks."""
        return bool(self.core_profiles and self.core_profiles[0].project_envs is not None)


@dataclass(frozen=True)
class BridgeDeployTarget:
    """Optional USB endpoint and allowed firmware profiles, default first."""

    device: str
    usb_port: str | None = None
    profiles: tuple[str, ...] = ()


@dataclass(frozen=True)
class BrokerSettings:
    """Connection for optional checks and uploads. Only the password variable name is stored."""

    host: str
    port: int = 1883
    username: str | None = None
    username_env: str | None = None
    password_env: str | None = None
    timeout: int | None = None
    tls_cacert: str | None = None
    tls_certfile: str | None = None
    tls_keyfile: str | None = None
    tls_insecure: bool = False


@dataclass(frozen=True)
class BridgeSettings:
    """One board and pin pair for the shared firmware, with optional per-device targets."""

    board: str | None = None
    rx_pin: int | None = None
    tx_pin: int | None = None
    max_rx_bytes_per_loop: int | None = None
    msgpack_frame_idle_timeout_ms: int | None = None
    bootstrap_request_interval_ms: int | None = None
    selected_devices: tuple[str, ...] = ()
    usb_port_template: str | None = None
    devices: tuple[BridgeDeployTarget, ...] = ()
    defines: dict[str, DefineValue] = field(default_factory=dict)
    build_flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class ActorTarget:
    """One LSH target controlled by a distributed click."""

    device: str
    actuators: Literal["all"] | tuple[ActuatorRef, ...]


@dataclass(frozen=True)
class NetworkClick:
    """Stack-level action attached to a controller network click declaration."""

    source_device: str
    source_button: str
    click_type: ClickType
    actors: tuple[ActorTarget, ...] = ()
    other_actors: tuple[str, ...] = ()


@dataclass(frozen=True)
class StackConfig:
    """Complete normalized stack TOML configuration."""

    path: Path
    core: CoreSettings
    mqtt: MqttSettings = field(default_factory=MqttSettings)
    coordinator: CoordinatorSettings = field(default_factory=CoordinatorSettings)
    node_red: NodeRedSettings = field(default_factory=NodeRedSettings)
    platformio: PlatformioSettings = field(default_factory=PlatformioSettings)
    broker: BrokerSettings | None = None
    bridge: BridgeSettings = field(default_factory=BridgeSettings)
    network_clicks: tuple[NetworkClick, ...] = ()
