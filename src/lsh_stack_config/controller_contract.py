"""Translate local controller facts into inputs for one shared Bridge firmware."""

from __future__ import annotations

import re
from typing import Final, cast

from .errors import StackConfigError
from .models import JsonObject, StackConfig
from .render_common import json_list, json_object

STACK_SCHEMA = "lsh-stack-config/v3"
HOMIE_DEVICE_ID = re.compile(r"[a-z0-9-]{1,32}")
TOPIC_SUFFIXES = {
    "input": "IN",
    "conf": "conf",
    "state": "state",
    "events": "events",
    "bridge": "bridge",
}
_UINT8_MAX: Final = 255
_UINT16_MAX: Final = 65535
MQTT_MAX_TOPIC_BYTES: Final = _UINT16_MAX
# espMqttClient stores incoming topics in a fixed buffer. Homie reserves 128 bytes.
_DEFAULT_RX_TOPIC_BYTES: Final = 128
_SERIAL_FIELDS = {
    "baud": ("ARDCOM_SERIAL_BAUD", 1, 0xFFFFFFFF),
    "pingIntervalMs": ("PING_INTERVAL_CONTROLLINO_MS", 1, _UINT16_MAX),
    "connectionTimeoutMs": ("CONNECTION_TIMEOUT_CONTROLLINO_MS", 1, _UINT16_MAX),
}

_SERIAL_DEFINES = {f"CONFIG_{name}": (low, high) for name, low, high in _SERIAL_FIELDS.values()}
_BRIDGE_FIELDS = {
    "CONFIG_ARDCOM_SERIAL_MAX_RX_BYTES_PER_LOOP": "max_rx_bytes_per_loop",
    "CONFIG_ARDCOM_SERIAL_MSGPACK_FRAME_IDLE_TIMEOUT_MS": "msgpack_frame_idle_timeout_ms",
    "CONFIG_BOOTSTRAP_REQUEST_INTERVAL_MS": "bootstrap_request_interval_ms",
}
_BRIDGE_BOUNDS = {
    **_SERIAL_DEFINES,
    "EMC_MAX_TOPIC_LENGTH": (_DEFAULT_RX_TOPIC_BYTES, _UINT16_MAX),
    "CONFIG_MQTT_COMMAND_QUEUE_CAPACITY": (1, _UINT8_MAX),
    "CONFIG_MQTT_MAX_COMMANDS_PER_LOOP": (1, _UINT8_MAX),
    "CONFIG_STATE_RECONCILE_INTERVAL_MS": (1, 0x7FFFFFFF),
    "CONFIG_STATE_REFRESH_TIMEOUT_MS": (1, 0x7FFFFFFF),
    "CONFIG_SERIAL_REQUEST_TX_RETRY_MS": (1, 0x7FFFFFFF),
    "CONFIG_MQTT_RETRY_INTERVAL_MS": (1, 0x7FFFFFFF),
    "CONFIG_TOPOLOGY_SAVE_RETRY_INTERVAL_MS": (1, 0x7FFFFFFF),
    "CONFIG_TOPOLOGY_REBOOT_GRACE_MS": (1, 0x7FFFFFFF),
    "CONFIG_STATE_PUBLISH_SETTLE_INTERVAL_MS": (0, 0x7FFFFFFF // 4),
    "CONFIG_ACTUATOR_COMMAND_SETTLE_INTERVAL_MS": (1, 0x7FFFFFFF),
    "CONFIG_ACTUATOR_COMMAND_MIN_INTERVAL_MS": (1, 0x7FFFFFFF),
    "CONFIG_ACTUATOR_COMMAND_MAX_PENDING_MS": (1, 0x7FFFFFFF),
    "CONFIG_ACTUATOR_COMMAND_MAX_MUTATION_COUNT": (1, _UINT16_MAX),
    "CONFIG_LSH_BRIDGE_DISABLE_RESET_TRIGGER": (0, 1),
    "CONFIG_LSH_BRIDGE_IMPL_STORAGE_SIZE": (1, 0xFFFFFFFF),
    "CONFIG_MAX_NAME_LENGTH": (1, _UINT8_MAX),
    "CONFIG_MAX_ACTUATORS": (0, _UINT8_MAX),
    "CONFIG_MAX_BUTTONS": (0, _UINT8_MAX),
}


def managed_define(name: str) -> bool:
    """Raw flags cannot override settings shared by the generator and the firmware."""
    return (
        name in _BRIDGE_BOUNDS
        or name in _BRIDGE_FIELDS
        or name
        in {
            "HOMIE_CONVENTION_VERSION",
            "CONFIG_HOMIE_FIRMWARE_VERSION",
            "CONFIG_ARDCOM_SERIAL_TIMEOUT_MS",
            "CONFIG_ARDCOM_SERIAL_RX_PIN",
            "CONFIG_ARDCOM_SERIAL_TX_PIN",
        }
        or name.startswith(
            ("CONFIG_MAX_", "CONFIG_MQTT_TOPIC_", "CONFIG_MQTT_QOS_", "CONFIG_MSG_PACK")
        )
    )


def string_define(name: str, value: str) -> str:
    """Quote a PlatformIO C string with the escaping used by both codecs."""
    return f'-D{name}=\\"{value}\\"'


def _validate_serial(link: JsonObject, key: str) -> None:
    if link.get("codec") not in ("json", "msgpack"):
        raise StackConfigError(f"controllers.{key}.serial.codec must be json or msgpack.")
    for field, (_, minimum, maximum) in _SERIAL_FIELDS.items():
        value = link.get(field)
        if type(value) is not int or not minimum <= value <= maximum:
            raise StackConfigError(f"serial.{field} must be an integer in {minimum}..{maximum}.")

    if extra := link.keys() - _SERIAL_FIELDS.keys() - {"codec"}:
        raise StackConfigError(
            f"Unknown serial fields in controllers.{key}: {', '.join(sorted(extra))}."
        )
    if cast("int", link["connectionTimeoutMs"]) <= cast("int", link["pingIntervalMs"]):
        raise StackConfigError("serial.connectionTimeoutMs must exceed serial.pingIntervalMs.")


def deployment_input(core_export: JsonObject) -> JsonObject:
    """Read the Core contract once. Only the launcher supplies deployment data."""
    export = json_object(core_export, "core export")
    if export.get("schema") != "lsh-core-config/v2":
        raise StackConfigError(
            "Unsupported Core export. Use a Core generator that produces lsh-core-config/v2."
        )
    controllers: JsonObject = {}
    names: set[str] = set()
    serial: JsonObject | None = None
    for key, raw in json_object(export.get("controllers"), "controllers").items():
        controller = dict(json_object(raw, f"controllers.{key}"))
        name = controller.get("deviceName")
        if not isinstance(name, str) or not HOMIE_DEVICE_ID.fullmatch(name):
            raise StackConfigError(
                f"devices.{key}.name must match the Homie device ID "
                "(1-32 lowercase letters, digits or hyphens). "
                f"Change only name under [devices.{key}] and keep the key and ID lock."
            )
        if name in names:
            raise StackConfigError(f"Duplicate controller name {name!r}.")
        names.add(name)
        link = json_object(controller.pop("serial", None), f"controllers.{key}.serial")
        _validate_serial(link, key)
        if serial is not None and link != serial:
            raise StackConfigError(
                f"controllers.{key}.serial differs. One shared Bridge firmware requires "
                "the same baud, codec, ping interval and connection timeout."
            )
        serial = link
        controllers[key] = controller

    if serial is None:
        raise StackConfigError("Core export has no controllers.")
    wire = json_object(export.get("wire"), "wire")
    for field in ("major", "deviceDetails", "actuatorsState", "ping"):
        if type(wire.get(field)) is not int:
            raise StackConfigError(f"wire.{field} must be an integer.")
    return {
        "schema": STACK_SCHEMA,
        "wire": wire,
        "controllers": controllers,
        "bridge": {"serial": serial},
    }


def _controller_flags(controllers: JsonObject, serial: JsonObject) -> dict[str, int]:
    """A shared binary must fit the largest count for each resource independently."""
    capacities = {"CONFIG_MAX_ACTUATORS": 0, "CONFIG_MAX_BUTTONS": 0, "CONFIG_MAX_NAME_LENGTH": 0}
    for key, raw in controllers.items():
        controller = json_object(raw)
        for field in ("actuators", "buttons"):
            limit = f"CONFIG_MAX_{field.upper()}"
            resources = json_list(controller.get(field), f"controllers.{key}.{field}")
            capacities[limit] = max(capacities[limit], len(resources))
        capacities["CONFIG_MAX_NAME_LENGTH"] = max(
            capacities["CONFIG_MAX_NAME_LENGTH"], len(str(controller["deviceName"]).encode())
        )
    for field, (name, _, _) in _SERIAL_FIELDS.items():
        capacities[f"CONFIG_{name}"] = cast("int", serial[field])
    return capacities


def bridge_flags(
    config: StackConfig, stack: JsonObject, protocol: str, inbound: list[str]
) -> list[str]:
    """Set each define once, after checking the final values used by the firmware."""
    serial = json_object(json_object(stack["bridge"])["serial"])
    numbers = _controller_flags(json_object(stack["controllers"]), serial)
    mqtt = config.mqtt
    # The firmware owns the fixed topic suffixes and QoS levels.
    flags = [
        string_define("CONFIG_MQTT_TOPIC_BASE", mqtt.lsh_base_path.rstrip("/")),
        string_define("CONFIG_MQTT_TOPIC_SERVICE", mqtt.service_topic),
    ]
    if serial["codec"] == "msgpack":
        flags.append("-DCONFIG_MSG_PACK_ARDUINO")
    if protocol == "msgpack":
        flags.append("-DCONFIG_MSG_PACK_MQTT")

    # Omit unset receiver options so each Bridge keeps its own firmware defaults.
    for define, field in _BRIDGE_FIELDS.items():
        value = getattr(config.bridge, field)
        if value is not None:
            flags.append(f"-D{define}={value}U")
    _apply_defines(config, numbers, flags)
    check_capacity(numbers, mqtt.lsh_base_path, inbound)
    flags.extend(f"-D{name}={value}U" for name, value in numbers.items())
    flags.extend(config.bridge.build_flags)
    return flags


def _apply_defines(config: StackConfig, numbers: dict[str, int], flags: list[str]) -> None:
    for name, value in config.bridge.defines.items():
        if name in _BRIDGE_FIELDS:
            setting = _BRIDGE_FIELDS[name].removesuffix("_ms")
            raise StackConfigError(f"Set {name} via bridge.{setting}.")
        if name in _SERIAL_DEFINES:
            raise StackConfigError(
                f"Set {name} via the serial and timing options in lsh_devices.toml."
            )
        if name in _BRIDGE_BOUNDS:
            number = str(value).removesuffix("U")
            if not re.fullmatch(r"[0-9]{1,10}", number):
                raise StackConfigError(f"{name} must be an unsigned integer.")
            if name.startswith("CONFIG_MAX_") and int(number) < numbers[name]:
                raise StackConfigError(
                    f"{name} must be an unsigned integer of at least {numbers[name]}."
                )
            numbers[name] = int(number)
        elif managed_define(name):
            raise StackConfigError(f"{name} conflicts with the generated configuration.")
        elif value is True:
            flags.append(f"-D{name}")
        elif value is not False:
            flags.append(f"-D{name}={value}")


def check_capacity(numbers: dict[str, int], base: str, inbound: list[str]) -> None:
    """Validate buffer widths and relationships on the actual numeric values."""
    for name, value in numbers.items():
        low, high = _BRIDGE_BOUNDS[name]
        if not low <= value <= high:
            raise StackConfigError(f"{name} must be an unsigned integer in {low}..{high}.")

    if numbers.get("CONFIG_ACTUATOR_COMMAND_MIN_INTERVAL_MS", 0) >= numbers.get(
        "CONFIG_ACTUATOR_COMMAND_MAX_PENDING_MS", 1000
    ):
        raise StackConfigError(
            "CONFIG_ACTUATOR_COMMAND_MIN_INTERVAL_MS must be below "
            "CONFIG_ACTUATOR_COMMAND_MAX_PENDING_MS."
        )

    # mqtt.hpp reserves three bytes in the base and two more per suffix.
    longest = max(map(len, TOPIC_SUFFIXES.values()))
    if len(base.encode()) + numbers["CONFIG_MAX_NAME_LENGTH"] + longest + 5 > _UINT8_MAX:
        raise StackConfigError("Shorten mqtt.lsh_base_path or CONFIG_MAX_NAME_LENGTH.")
    limit = numbers.get("EMC_MAX_TOPIC_LENGTH", _DEFAULT_RX_TOPIC_BYTES)
    if any(len(topic.encode()) > limit for topic in inbound):
        raise StackConfigError(
            f"A Bridge command or service topic exceeds EMC_MAX_TOPIC_LENGTH ({limit} bytes). "
            "Shorten mqtt.lsh_base_path or mqtt.service_topic."
        )
