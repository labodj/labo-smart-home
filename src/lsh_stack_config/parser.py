"""Strict TOML parser for ``lsh_stack.toml``."""

from __future__ import annotations

import ipaddress
import re
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, NoReturn, cast

from .controller_contract import MQTT_MAX_TOPIC_BYTES, managed_define
from .core_export import check_core_format
from .errors import StackConfigError
from .models import (
    DEFAULT_BRIDGE_PROFILES,
    DEFAULT_CORE_PROFILES,
    ActorTarget,
    ActuatorRef,
    BridgeDeployTarget,
    BridgeProfileSettings,
    BridgeSettings,
    BrokerSettings,
    ContextTarget,
    CoordinatorSettings,
    CoreProfileSettings,
    CoreSettings,
    DefineValue,
    MqttCodec,
    MqttSettings,
    NetworkClick,
    NodeRedSettings,
    PlatformioSettings,
    StackConfig,
)
from .paths import absolute_path, expand_home
from .platformio_utils import project_core_profiles

TomlTable = dict[str, object]

_DURATION_RE = re.compile(r"([0-9]+)(ms|s|m|h)")
_DURATION_MS = {"ms": 1, "s": 1000, "m": 60_000, "h": 3_600_000}
_CONTEXT_VALUES = {"none", "flow", "global"}
_NODE_RED_ACTOR_CONTEXT_VALUES = {"flow", "global"}
_MQTT_CODECS = {"auto", "json", "msgpack"}
_CLICK_TYPES = {"long", "super_long"}
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_UINT8_MAX = 255
# The coordinator waits for retained data before requesting a BOOT replay.
_STARTUP_BOOT_DELAY_MS = 500
_STACK_VERSION = 3
_MAX_TIMER_MS = 2_147_483_647


@dataclass(frozen=True)
class _TomlReader:
    table: TomlTable
    path: str

    def reject_unknown(self, allowed: set[str]) -> None:
        _reject_unknown(self.table, allowed, self.path)

    def path_value(self, key: str, default: str, base_dir: Path) -> Path:
        return _path(self.table.get(key, default), f"{self.path}.{key}", base_dir)

    def optional_path(self, key: str, base_dir: Path) -> Path | None:
        if key not in self.table or self.table[key] is None:
            return None
        return _path(self.table[key], f"{self.path}.{key}", base_dir)

    def string(self, key: str, default: str) -> str:
        return _required_string(self.table.get(key, default), f"{self.path}.{key}")

    def boolean(self, key: str, *, default: bool) -> bool:
        return _bool(self.table.get(key, default), f"{self.path}.{key}")

    def required_array(self, key: str) -> list[object]:
        if key not in self.table:
            _fail(f"{self.path}.{key} is required.")
        return _array(self.table[key], f"{self.path}.{key}")


def load_stack_config(path: Path, *, core_only: bool = False) -> StackConfig:
    """Load and normalize a stack TOML file."""
    source = absolute_path(path)
    try:
        with source.open("rb") as handle:
            raw = tomllib.load(handle)
    except OSError as exc:
        _fail(f"cannot read {source}: {exc}")
    except tomllib.TOMLDecodeError as exc:
        _fail(f"{source} is not valid TOML: {exc}")

    return parse_stack_config(source, raw, core_only=core_only)


def parse_stack_config(source: Path, raw: TomlTable, *, core_only: bool = False) -> StackConfig:
    """Normalize a loaded or proposed project before any files are written."""
    version = raw.get("schema_version")
    if type(version) is not int or version != _STACK_VERSION:
        _fail(f"{source} requires integer schema_version = {_STACK_VERSION}.")
    core = _parse_core(_table(raw.get("core", {}), "core"), source.parent)
    platformio = _parse_platformio(
        _table(raw.get("platformio", {}), "platformio"),
        source.parent,
        core.devices,
        core_only=core_only,
    )
    # A bad MQTT option must never prevent rebuilding a local light switch.
    if core_only:
        return StackConfig(path=source, core=core, platformio=platformio)
    _reject_unknown(
        raw,
        {
            "schema_version",
            "core",
            "mqtt",
            "coordinator",
            "node_red",
            "platformio",
            "broker",
            "bridge",
            "network_clicks",
        },
        "root",
    )
    coordinator = _parse_coordinator(_table(raw.get("coordinator", {}), "coordinator"))
    clicks = _parse_network_clicks(raw.get("network_clicks", []))
    return StackConfig(
        path=source,
        core=core,
        mqtt=_parse_mqtt(_table(raw.get("mqtt", {}), "mqtt")),
        coordinator=coordinator,
        node_red=_parse_node_red(
            _table(raw.get("node_red", {}), "node_red"), coordinator.other_devices_prefix, clicks
        ),
        platformio=platformio,
        broker=_parse_broker(_table(raw["broker"], "broker")) if "broker" in raw else None,
        bridge=_parse_bridge(_table(raw.get("bridge", {}), "bridge")),
        network_clicks=clicks,
    )


def _parse_core(table: TomlTable, base_dir: Path) -> CoreSettings:
    reader = _TomlReader(table, "core")
    reader.reject_unknown({"devices", "tool", "selected_devices"})
    devices = reader.path_value("devices", "lsh_devices.toml", base_dir)
    check_core_format(devices)
    tool = reader.optional_path("tool", base_dir)
    selected_devices = _device_selection(table, "core")
    return CoreSettings(devices=devices, tool=tool, selected_devices=selected_devices)


def _parse_mqtt(table: TomlTable) -> MqttSettings:
    _reject_unknown(table, {"codec", "lsh_base_path", "homie_base_path", "service_topic"}, "mqtt")
    codec = _choice(table.get("codec", "json"), _MQTT_CODECS, "mqtt.codec")
    lsh_base_path = _topic_base(table.get("lsh_base_path", "LSH/"), "mqtt.lsh_base_path")
    homie_base_path = _topic_base(table.get("homie_base_path", "homie/5/"), "mqtt.homie_base_path")
    if not re.fullmatch(r"[a-z0-9-]{1,48}/5/", homie_base_path):
        _fail("mqtt.homie_base_path must be a Homie 5 root such as homie/5/.")
    service_topic = _concrete_topic(
        table.get("service_topic", "LSH/Node-RED/SRV"), "mqtt.service_topic"
    )
    # These two values also become quoted PlatformIO compiler arguments.
    for field, topic in (("lsh_base_path", lsh_base_path), ("service_topic", service_topic)):
        if re.search(r"""[\s"'\\;]|\$\{""", topic):
            _fail(f"mqtt.{field} contains characters that cannot be used in a Bridge build flag.")
    return MqttSettings(
        codec=cast("MqttCodec", codec),
        lsh_base_path=lsh_base_path,
        homie_base_path=homie_base_path,
        service_topic=service_topic,
    )


def _context_path(raw: object, path: str) -> str:
    """Every segment maps to one property in a Node-RED context store."""
    value = _required_string(raw, path)
    for part in value.split("."):
        if not _is_context_id(part):
            _fail(f"{path} must use simple names separated by dots, e.g. lsh.state.")
    return value


def _is_context_id(value: str) -> bool:
    return value not in {"__proto__", "constructor", "prototype"} and bool(
        re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]*", value)
    )


def _parse_coordinator(table: TomlTable) -> CoordinatorSettings:
    _reject_unknown(
        table,
        {
            "other_devices_prefix",
            "click_timeout",
            "click_cleanup_interval",
            "watchdog_interval",
            "interrogate_threshold",
            "ping_timeout",
            "initial_state_timeout",
            "other_actors_topic",
        },
        "coordinator",
    )
    other_actors_topic = (
        _concrete_topic(table["other_actors_topic"], "coordinator.other_actors_topic")
        if "other_actors_topic" in table and table["other_actors_topic"] is not None
        else None
    )
    defaults = CoordinatorSettings()

    def seconds(key: str, default: float) -> float:
        if key not in table:
            return default
        milliseconds = _duration_ms(table[key], f"coordinator.{key}")
        value = milliseconds / 1000
        if round(value * 1000) != milliseconds:
            _fail(f"coordinator.{key} loses millisecond precision in JSON seconds.")
        return value

    settings = CoordinatorSettings(
        other_devices_prefix=_context_path(
            table.get("other_devices_prefix", defaults.other_devices_prefix),
            "coordinator.other_devices_prefix",
        ),
        click_timeout=seconds("click_timeout", defaults.click_timeout),
        click_cleanup_interval=seconds("click_cleanup_interval", defaults.click_cleanup_interval),
        watchdog_interval=seconds("watchdog_interval", defaults.watchdog_interval),
        interrogate_threshold=seconds("interrogate_threshold", defaults.interrogate_threshold),
        ping_timeout=seconds("ping_timeout", defaults.ping_timeout),
        initial_state_timeout=seconds("initial_state_timeout", defaults.initial_state_timeout),
        other_actors_topic=other_actors_topic,
    )
    # Node.js schedules out-of-range delays at 1 ms. Only these values are
    # scheduled directly. Click expiry and ping thresholds use elapsed time.
    for field in (
        "watchdog_interval",
        "click_cleanup_interval",
        "initial_state_timeout",
        "ping_timeout",
    ):
        if not 1 <= getattr(settings, field) * 1000 <= _MAX_TIMER_MS:
            _fail(f"coordinator.{field} must fit a Node.js timer (1 to {_MAX_TIMER_MS} ms).")
    # Compare whole milliseconds so an exact fit cannot drift past the limit.
    startup_ms = (
        _STARTUP_BOOT_DELAY_MS
        + round(settings.initial_state_timeout * 1000)
        + round(settings.ping_timeout * 1000)
    )
    if startup_ms > _MAX_TIMER_MS:
        _fail(
            "coordinator.initial_state_timeout and ping_timeout together exceed the startup timer."
        )
    return settings


def _parse_node_red(
    table: TomlTable, prefix: str, clicks: tuple[NetworkClick, ...]
) -> NodeRedSettings:
    _reject_unknown(
        table,
        {
            "expose_state_context",
            "expose_state_key",
            "export_topics",
            "export_topics_key",
            "expose_config_context",
            "expose_config_key",
            "other_actors_context",
        },
        "node_red",
    )
    settings = NodeRedSettings(
        expose_state_context=_context(
            table.get("expose_state_context", "global"),
            "node_red.expose_state_context",
        ),
        expose_state_key=_context_path(
            table.get("expose_state_key", "lsh_state"),
            "node_red.expose_state_key",
        ),
        export_topics=_context(table.get("export_topics", "flow"), "node_red.export_topics"),
        export_topics_key=_context_path(
            table.get("export_topics_key", "lsh_topics"),
            "node_red.export_topics_key",
        ),
        expose_config_context=_context(
            table.get("expose_config_context", "global"),
            "node_red.expose_config_context",
        ),
        expose_config_key=_context_path(
            table.get("expose_config_key", "lsh_config"),
            "node_red.expose_config_key",
        ),
        other_actors_context=cast(
            "Literal['flow', 'global']",
            _choice(
                table.get("other_actors_context", "global"),
                _NODE_RED_ACTOR_CONTEXT_VALUES,
                "node_red.other_actors_context",
            ),
        ),
    )
    # Each helper stores state and optional metadata below its actor ID.
    destinations = {
        f"{settings.other_actors_context}.{prefix}.{name}": "external actor"
        for click in clicks
        for name in click.other_actors
    }
    for scope, key, field in (
        (settings.expose_state_context, settings.expose_state_key, "expose_state_key"),
        (settings.export_topics, settings.export_topics_key, "export_topics_key"),
        (settings.expose_config_context, settings.expose_config_key, "expose_config_key"),
    ):
        if scope == "none":
            continue
        target = f"{scope}.{key}"
        for other, previous in destinations.items():
            if target == other or target.startswith(other + ".") or other.startswith(target + "."):
                _fail(
                    f"node_red.{field} and {previous} overlap at {target} and {other}. "
                    "Choose separate keys."
                )
        destinations[target] = field
    return settings


def _parse_platformio(
    table: TomlTable, base_dir: Path, devices: Path, *, core_only: bool = False
) -> PlatformioSettings:
    if core_only:
        table = {key: value for key, value in table.items() if not key.startswith("bridge_")}
    reader = _TomlReader(table, "platformio")
    reader.reject_unknown(
        {
            "core_project",
            "bridge_project",
            "core_extra_script",
            "core_profiles",
            "core_env_prefix",
            "bridge_env_prefix",
            "bridge_profiles",
        },
    )
    project = reader.optional_path("core_project", base_dir) or devices.parent
    if "core_profiles" in table:
        core_profiles = tuple(
            _parse_core_profile(item, index)
            for index, item in enumerate(reader.required_array("core_profiles"))
        )
    else:
        core_profiles = project_core_profiles(project, devices) or DEFAULT_CORE_PROFILES
        if core_profiles[0].project_envs and (
            {"core_extra_script", "core_env_prefix"} & table.keys()
        ):
            _fail("Configure scripts and environment names in the existing Core platformio.ini.")
    _reject_duplicates([p.name for p in core_profiles], "platformio.core_profiles.name")
    _require_single_default_profile(core_profiles, "platformio.core_profiles")

    bridge_profiles: tuple[BridgeProfileSettings, ...] = DEFAULT_BRIDGE_PROFILES
    if not core_only and "bridge_profiles" in table:
        bridge_profiles = tuple(
            _parse_bridge_profile(item, index)
            for index, item in enumerate(reader.required_array("bridge_profiles"))
        )
        _reject_duplicates([p.name for p in bridge_profiles], "platformio.bridge_profiles.name")
        _require_single_default_profile(bridge_profiles, "platformio.bridge_profiles")
    return PlatformioSettings(
        core_project=project,
        bridge_project=reader.optional_path("bridge_project", base_dir) or base_dir / "bridge",
        core_extra_script=reader.optional_path("core_extra_script", base_dir),
        core_profiles=core_profiles,
        core_env_prefix=reader.string("core_env_prefix", "core"),
        bridge_env_prefix=reader.string("bridge_env_prefix", "bridge"),
        bridge_profiles=bridge_profiles,
    )


def _parse_core_profile(raw: object, index: int) -> CoreProfileSettings:
    path = f"platformio.core_profiles[{index}]"
    table = _table(raw, path)
    _reject_unknown(table, {"name", "extends", "default"}, path)
    name = _required_string(table.get("name"), f"{path}.name")
    return CoreProfileSettings(
        name=name,
        base_env=_required_string(table.get("extends"), f"{path}.extends"),
        default=_bool(table.get("default", False), f"{path}.default"),
    )


def _parse_bridge_profile(raw: object, index: int) -> BridgeProfileSettings:
    path = f"platformio.bridge_profiles[{index}]"
    table = _table(raw, path)
    _reject_unknown(table, {"name", "extends", "default", "ota"}, path)
    name = _required_string(table.get("name"), f"{path}.name")
    if name in {"usb", "ota", "batch", "all"}:
        _fail(f"{path}.name is reserved.")
    return BridgeProfileSettings(
        name=name,
        base_env=_required_string(table.get("extends"), f"{path}.extends"),
        default=_bool(table.get("default", False), f"{path}.default"),
        ota=_bool(table.get("ota", True), f"{path}.ota"),
    )


def _device_selection(table: TomlTable, section: str) -> tuple[str, ...]:
    if "selected_devices" not in table:
        return ()
    path = f"{section}.selected_devices"
    keys = tuple(key.lower() for key in _string_list(table["selected_devices"], path))
    if not keys:
        _fail(f"{path} must list at least one Core key, or omit it for all.")
    _reject_duplicates(keys, path)
    return keys


def _bridge_targets(raw_devices: TomlTable) -> tuple[BridgeDeployTarget, ...]:
    devices: list[BridgeDeployTarget] = []
    for device, raw_target in raw_devices.items():
        target = _table(raw_target, f"bridge.devices.{device}")
        _reject_unknown(
            target,
            {"usb_port", "profiles"},
            f"bridge.devices.{device}",
        )
        profiles = _string_list(target.get("profiles", []), f"bridge.devices.{device}.profiles")
        if "profiles" in target and (not profiles or len(profiles) != len(set(profiles))):
            _fail(f"bridge.devices.{device}.profiles must be nonempty and unique.")
        devices.append(
            BridgeDeployTarget(
                device=_required_string(device, f"bridge.devices.{device}").lower(),
                usb_port=(
                    _required_string(target["usb_port"], f"bridge.devices.{device}.usb_port")
                    if "usb_port" in target
                    else None
                ),
                profiles=tuple(profiles),
            )
        )
    _reject_duplicates([entry.device for entry in devices], "bridge.devices")
    return tuple(devices)


def _usb_port_template(value: object) -> str:
    field = "bridge.usb_port_template"
    template = _required_string(value, field)
    # Accept literal text and escaped braces, plus exactly the named placeholder.
    if not re.fullmatch(r"(?:[^{}]|\{\{|\}\}|\{device\})*", template):
        _fail(f"{field}: {template!r} is invalid. Use {{device}} as the placeholder.")
    return template


def valid_broker_host(host: str) -> bool:
    """Reject URLs, credential strings and host:port pairs. Allow literal IPv6 addresses."""
    if not host or re.search(r"[@/?#\\\[\]\s\x00-\x1f]", host):
        return False
    if ":" in host or re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", host):
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return False
    return True


def _parse_broker(table: TomlTable) -> BrokerSettings:
    reader = _TomlReader(table, "broker")
    reader.reject_unknown(
        {
            "host",
            "port",
            "username",
            "username_env",
            "password_env",
            "timeout",
            "tls_cacert",
            "tls_certfile",
            "tls_keyfile",
            "tls_insecure",
        }
    )
    host = _required_string(table.get("host"), "broker.host")
    if not valid_broker_host(host):
        _fail("broker.host must be just a host or IP. Set broker.port separately.")
    username = _optional_string(table, "username", "broker")
    username_env = _optional_env_var(table, "username_env", "broker")
    password_env = _optional_env_var(table, "password_env", "broker")
    if username and username_env:
        _fail("broker cannot set both username and username_env.")
    if password_env and not (username or username_env):
        _fail("broker.password_env requires username or username_env.")
    cert = _optional_string(table, "tls_certfile", "broker")
    key = _optional_string(table, "tls_keyfile", "broker")
    if key and not cert:
        _fail("broker.tls_keyfile requires tls_certfile.")
    timeout = None
    if "timeout" in table:
        timeout, remainder = divmod(_duration_ms(table["timeout"], "broker.timeout"), 1000)
        if remainder:
            _fail("broker.timeout must be a whole number of seconds, e.g. '30s'.")
    return BrokerSettings(
        host=host,
        port=_int(table.get("port", 1883), "broker.port", minimum=1, maximum=65535),
        username=username,
        username_env=username_env,
        password_env=password_env,
        timeout=timeout,
        tls_cacert=_optional_string(table, "tls_cacert", "broker"),
        tls_certfile=cert,
        tls_keyfile=key,
        tls_insecure=reader.boolean("tls_insecure", default=False),
    )


BOARD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
# HardwareSerial.begin takes signed 8-bit Arduino pin numbers. Validate actual GPIO
# capabilities against the selected target in the Bridge, without a board catalog.
MAX_SERIAL_PIN = 127


def _parse_bridge(table: TomlTable) -> BridgeSettings:
    _reject_unknown(
        table,
        {
            "board",
            "rx_pin",
            "tx_pin",
            "max_rx_bytes_per_loop",
            "msgpack_frame_idle_timeout",
            "bootstrap_request_interval",
            "selected_devices",
            "usb_port_template",
            "devices",
            "defines",
            "build_flags",
        },
        "bridge",
    )
    board = _optional_string(table, "board", "bridge")
    if board and not BOARD_ID.fullmatch(board):
        _fail("bridge.board must be a PlatformIO board ID, for example esp32dev.")
    rx = tx = None
    if board not in (None, "esp32dev") or "rx_pin" in table or "tx_pin" in table:
        if not {"rx_pin", "tx_pin"} <= table.keys():
            _fail("Set bridge.rx_pin and bridge.tx_pin to match the board wiring.")
        rx = _int(table["rx_pin"], "bridge.rx_pin", minimum=0, maximum=MAX_SERIAL_PIN)
        tx = _int(table["tx_pin"], "bridge.tx_pin", minimum=0, maximum=MAX_SERIAL_PIN)
        if rx == tx:
            _fail("The Bridge serial RX and TX pins must be different.")

    return BridgeSettings(
        board=board,
        rx_pin=rx,
        tx_pin=tx,
        max_rx_bytes_per_loop=_int(
            table["max_rx_bytes_per_loop"], "bridge.max_rx_bytes_per_loop", minimum=1, maximum=65535
        )
        if "max_rx_bytes_per_loop" in table
        else None,
        msgpack_frame_idle_timeout_ms=_bridge_duration(table, "msgpack_frame_idle_timeout"),
        bootstrap_request_interval_ms=_bridge_duration(table, "bootstrap_request_interval"),
        selected_devices=_device_selection(table, "bridge"),
        usb_port_template=_usb_port_template(table["usb_port_template"])
        if "usb_port_template" in table
        else None,
        devices=_bridge_targets(_table(table.get("devices", {}), "bridge.devices")),
        defines=_parse_defines(_table(table.get("defines", {}), "bridge.defines")),
        build_flags=_parse_bridge_build_flags(table.get("build_flags", [])),
    )


def _parse_defines(table: TomlTable) -> dict[str, DefineValue]:
    defines = {}
    for name, raw_value in table.items():
        path = f"bridge.defines.{name}"
        if _IDENTIFIER_RE.fullmatch(name) is None:
            _fail(f"{path} must be a valid C/C++ preprocessor define name.")
        if name in {"CONFIG_ARDCOM_SERIAL_RX_PIN", "CONFIG_ARDCOM_SERIAL_TX_PIN"}:
            _fail(f"Use bridge.rx_pin and bridge.tx_pin instead of {path}.")
        value = _define_value(raw_value, path)
        if isinstance(value, bool) and managed_define(name):
            _fail(f"{path} requires a value, not a boolean switch.")
        defines[name] = value
    return defines


def _parse_bridge_build_flags(raw: object) -> tuple[str, ...]:
    flags = _string_list(raw, "bridge.build_flags")
    # Check split tokens too, for example ["-D", "CONFIG_MAX_BUTTONS=1"].
    for name in re.findall(
        r"""(?:^|\s)["']?-[DU]\s*["']?([A-Za-z_][A-Za-z0-9_]*)""", " ".join(flags)
    ):
        if managed_define(name):
            _fail(f"bridge.build_flags cannot override {name}. Remove the raw flag.")
    return tuple(flags)


def _define_value(raw: object, path: str) -> DefineValue:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        value = raw.strip()
        if not value:
            _fail(f"{path} must not be empty.")
        return value
    return _fail(f"{path} must be a string, integer or boolean.")


def _external_actor_ids(raw: object, path: str) -> tuple[str, ...]:
    actors = _string_list(raw, path)
    for index, name in enumerate(actors):
        if not _is_context_id(name):
            _fail(f"{path}[{index}] must be a simple ID such as living_room.")
    _reject_duplicates(actors, path)
    return tuple(actors)


def _parse_network_clicks(raw: object) -> tuple[NetworkClick, ...]:
    if not isinstance(raw, list):
        _fail("network_clicks must be an array of tables.")

    clicks: list[NetworkClick] = []
    seen_clicks: dict[tuple[str, str, str], int] = {}
    for index, item in enumerate(raw):
        path = f"network_clicks[{index}]"
        table = _table(item, path)
        _reject_unknown(table, {"source", "type", "actors", "other_actors"}, path)
        source = _required_string(table.get("source"), f"{path}.source")
        source_device, source_button = _split_source(source, f"{path}.source")
        if "type" not in table:
            _fail(f"{path}.type is required. Choose 'long' or 'super_long'.")
        click_type = _choice(table["type"], _CLICK_TYPES, f"{path}.type")
        actors = tuple(
            _parse_actor(actor, f"{path}.actors")
            for actor in _array(table.get("actors", []), f"{path}.actors")
        )
        other_actors = _external_actor_ids(table.get("other_actors", []), f"{path}.other_actors")
        _reject_duplicates([actor.device for actor in actors], f"{path}.actors.device")
        if not actors and not other_actors:
            _fail(f"{path} must define at least one target in actors or other_actors.")
        click_key = (source_device, source_button, click_type)
        previous_index = seen_clicks.get(click_key)
        if previous_index is not None:
            _fail(
                f"{path} duplicates network_clicks[{previous_index}]: "
                f"{source_device}.{source_button} {click_type}."
            )
        seen_clicks[click_key] = index
        clicks.append(
            NetworkClick(
                source_device=source_device,
                source_button=source_button,
                click_type=cast("Literal['long', 'super_long']", click_type),
                actors=actors,
                other_actors=other_actors,
            )
        )
    return tuple(clicks)


def _parse_actor(raw: object, path: str) -> ActorTarget:
    table = _table(raw, path)
    _reject_unknown(table, {"device", "actuators"}, path)
    device = _required_string(table.get("device"), f"{path}.device").lower()
    if "actuators" not in table:
        _fail(f"{path}.actuators is required. Choose 'all' or a non-empty list of relays.")
    actuators_raw = table["actuators"]
    if actuators_raw == "all":
        actuators: Literal["all"] | tuple[ActuatorRef, ...] = "all"
    else:
        actuators = tuple(
            _actuator_ref(value, f"{path}.actuators")
            for value in _array(actuators_raw, f"{path}.actuators")
        )
        _reject_duplicates(list(actuators), f"{path}.actuators")
        if not actuators:
            _fail(f"{path}.actuators must not be empty.")
    return ActorTarget(device=device, actuators=actuators)


def _split_source(value: str, path: str) -> tuple[str, str]:
    device, _, button = value.rpartition(".")
    if not device or not _IDENTIFIER_RE.fullmatch(button):
        _fail(f"{path} must use the form '<device>.<button>'.")
    return device.lower(), button


def _duration_ms(raw: object, path: str, *, maximum: int = (1 << 53) - 1) -> int:
    """Parse in whole milliseconds. Only JSON options are expressed in seconds."""
    match = _DURATION_RE.fullmatch(raw) if isinstance(raw, str) else None
    if not match:
        _fail(f"{path} requires a positive integer with a unit, e.g. '250ms', '2s', '1m' or '1h'.")
    try:
        milliseconds = int(match[1]) * _DURATION_MS[match[2]]
    except ValueError:
        _fail(f"{path} exceeds {maximum} ms.")
    if not 1 <= milliseconds <= maximum:
        _fail(f"{path} must be in 1..{maximum} ms.")
    return milliseconds


def _bridge_duration(table: TomlTable, key: str) -> int | None:
    if key not in table:
        return None
    # Leave half a 32-bit clock cycle to observe an elapsed deadline.
    return _duration_ms(table[key], f"bridge.{key}", maximum=0x7FFFFFFF)


def _topic_base(raw: object, path: str) -> str:
    value = _required_string(raw, path)
    if not value.endswith("/"):
        _fail(f"{path} must end with '/'.")
    _reject_mqtt_wildcards(value, path)
    return value


def _concrete_topic(raw: object, path: str) -> str:
    value = _required_string(raw, path)
    if value.endswith("/"):
        _fail(f"{path} must not end with '/'.")
    _reject_mqtt_wildcards(value, path)
    return value


def _reject_mqtt_wildcards(value: str, path: str) -> None:
    if len(value.encode()) > MQTT_MAX_TOPIC_BYTES:
        _fail(f"{path} exceeds 65535 UTF-8 bytes.")
    if value.startswith("/") or "//" in value:
        _fail(f"{path} must not contain empty topic segments.")
    if re.search(r"[\x00-\x1f]", value):
        _fail(f"{path} must not contain control characters.")
    if "+" in value or "#" in value:
        _fail(f"{path} must not contain MQTT wildcards.")


def _path(raw: object, path: str, base_dir: Path) -> Path:
    value = _required_string(raw, path)
    candidate = expand_home(Path(value), path)
    if not candidate.is_absolute():
        candidate = base_dir / candidate
    return absolute_path(candidate)


def _context(raw: object, path: str) -> ContextTarget:
    return cast("ContextTarget", _choice(raw, _CONTEXT_VALUES, path))


def _choice(raw: object, allowed: set[str], path: str) -> str:
    value = _required_string(raw, path)
    if value not in allowed:
        choices = ", ".join(sorted(allowed))
        _fail(f"{path} must be one of: {choices}.")
    return value


def _actuator_ref(raw: object, path: str) -> ActuatorRef:
    if isinstance(raw, bool):
        _fail(f"{path} entries must be actuator names or numeric ids.")
    if isinstance(raw, int):
        if raw < 1 or raw > _UINT8_MAX:
            _fail(f"{path} numeric ids must be in range 1..{_UINT8_MAX}.")
        return raw
    return _required_string(raw, path)


def _string_list(raw: object, path: str) -> list[str]:
    return [_required_string(item, path) for item in _array(raw, path)]


def _reject_duplicates(values: Sequence[object], path: str) -> None:
    seen: dict[object, int] = {}
    for index, value in enumerate(values):
        previous_index = seen.get(value)
        if previous_index is not None:
            _fail(f"{path}[{index}] duplicates {path}[{previous_index}]: {value!r}.")
        seen[value] = index


def _require_single_default_profile(
    profiles: Sequence[CoreProfileSettings | BridgeProfileSettings],
    path: str,
) -> None:
    if not profiles:
        _fail(f"{path} must define at least one profile.")
    defaults = [profile.name for profile in profiles if profile.default]
    if len(defaults) == 1:
        return
    if not defaults:
        _fail(f"exactly one {path} entry must set default = true.")
    _fail(f"only one {path} entry can set default = true: {', '.join(defaults)}.")


def _array(raw: object, path: str) -> list[object]:
    if not isinstance(raw, list):
        _fail(f"{path} must be an array.")
    return raw


def _table(raw: object, path: str) -> TomlTable:
    if not isinstance(raw, dict):
        _fail(f"{path} must be a table.")
    return raw


def _int(raw: object, path: str, *, minimum: int, maximum: int | None = None) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        _fail(f"{path} must be an integer.")
    if raw < minimum:
        _fail(f"{path} must be at least {minimum}.")
    if maximum is not None and raw > maximum:
        _fail(f"{path} must be at most {maximum}.")
    return raw


def _bool(raw: object, path: str) -> bool:
    if not isinstance(raw, bool):
        _fail(f"{path} must be a boolean.")
    return raw


def _required_string(raw: object, path: str) -> str:
    if not isinstance(raw, str):
        _fail(f"{path} must be a string.")
    value = raw.strip()
    if not value:
        _fail(f"{path} must not be empty.")
    return value


def _optional_string(table: TomlTable, key: str, path: str) -> str | None:
    return _required_string(table[key], f"{path}.{key}") if key in table else None


def _optional_env_var(table: TomlTable, key: str, path: str) -> str | None:
    value = _optional_string(table, key, path)
    if value is None:
        return None
    if _IDENTIFIER_RE.fullmatch(value) is None:
        _fail(f"{path}.{key} must be a valid environment variable name.")
    return value


def _reject_unknown(table: TomlTable, allowed: set[str], path: str) -> None:
    unknown = sorted(set(table) - allowed)
    if unknown:
        keys = ", ".join(unknown)
        _fail(f"{path} contains unknown keys: {keys}.")


def _fail(message: str) -> NoReturn:
    raise StackConfigError(message)
