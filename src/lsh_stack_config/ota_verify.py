# /// script
# requires-python = ">=3.11"
# dependencies = ["paho-mqtt>=2.1,<3", "msgpack>=1,<2"]
# ///
"""Check a bridge on demand or after a firmware update."""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import msgpack  # type: ignore[import-untyped]
import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

if TYPE_CHECKING:
    from paho.mqtt.properties import Properties
    from paho.mqtt.reasoncodes import ReasonCode


def _decode(payload: bytes | bytearray, codec: str) -> object:
    try:
        return msgpack.unpackb(payload) if codec == "msgpack" else json.loads(payload)
    except (ValueError, TypeError):
        return None


ACTUATORS_STATE = 2
MAX_BYTE = 255
WIRE_MAJOR = 3


def _packed_bits(state: object, count: int) -> int | None:
    if (
        not isinstance(state, dict)
        or type(state.get("p")) is not int
        or state.get("p") != ACTUATORS_STATE
    ):
        return None
    packed = state.get("s")
    if not isinstance(packed, list) or len(packed) != (count + 7) // 8:
        return None
    if not all(type(byte) is int and 0 <= byte <= MAX_BYTE for byte in packed):
        return None
    bits = int.from_bytes(bytes(packed), "little")
    return None if bits >> count else bits


@dataclass
class Mirror:
    """Compare the latest published actuator values in DEVICE_DETAILS wire order."""

    name: str
    home: str
    conf: str
    state: str
    ids: set[int]
    values: dict[str, bytes] = field(default_factory=dict)

    def topics(self) -> list[str]:
        """Subscribe only to the configured nodes of this device."""
        return [
            self.conf,
            self.state,
            f"{self.home}/$state",
            *(f"{self.home}/{node}/state" for node in sorted(self.ids)),
        ]

    def matches(self, codec: str) -> bool:
        """Check topology identity, packed length, padding and each published bit."""
        return self.problem(codec) is None

    def problem(self, codec: str) -> str | None:
        """Return the first unmet condition without logging MQTT payloads."""
        if self.values.get(f"{self.home}/$state") != b"ready":
            return "Homie state missing or not ready."
        if self.conf not in self.values or self.state not in self.values:
            return "Missing controller details or packed state."
        details = _decode(self.values[self.conf], codec)
        if not isinstance(details, dict) or type(details.get("p")) is not int or details["p"] != 1:
            return "Invalid controller details payload."
        if type(details.get("v")) is not int or details["v"] != WIRE_MAJOR:
            return "Incompatible wire protocol version."
        return self._state_problem(details, codec)

    def _state_problem(self, details: dict[str, object], codec: str) -> str | None:
        order = details.get("a")
        if (
            details.get("n") != self.name
            or not isinstance(order, list)
            or not all(type(i) is int for i in order)
            or len(order) != len(self.ids)
            or set(order) != self.ids
        ):
            return "Unexpected controller identity or actuator topology."
        bits = _packed_bits(_decode(self.values[self.state], codec), len(order))
        if bits is None:
            return "Invalid packed state payload."
        return self._actuator_problem(order, bits)

    def _actuator_problem(self, order: list[int], bits: int) -> str | None:
        for index, node in enumerate(order):
            actual = self.values.get(f"{self.home}/{node}/state")
            if actual not in (b"true", b"false"):
                return f"Missing or invalid Homie state for actuator {node}."
            if (actual == b"true") != bool(bits & (1 << index)):
                return f"State mismatch for actuator {node}."
        return None


_PROBE_SECONDS = 60


def _connect(config: Path, topics: list[str]) -> mqtt.Client:
    """Connect with the broker settings passed to the Homie updater."""
    broker = json.loads(config.read_text(encoding="utf-8"))["broker"]
    client = mqtt.Client(CallbackAPIVersion.VERSION2)
    for name in ("username", "password"):
        if env_name := broker.get(name + "_env"):
            broker[name] = os.environ[env_name]
    if broker.get("username") is not None:
        client.username_pw_set(broker["username"], broker.get("password"))
    if any(
        broker.get(key) for key in ("tls_cacert", "tls_certfile", "tls_keyfile", "tls_insecure")
    ):
        client.tls_set(
            broker.get("tls_cacert"), broker.get("tls_certfile"), broker.get("tls_keyfile")
        )
        client.tls_insecure_set(bool(broker.get("tls_insecure")))

    def on_connect(
        client: mqtt.Client,
        _: object,
        _flags: mqtt.ConnectFlags,
        rc: ReasonCode,
        _props: Properties | None,
    ) -> None:
        if rc.is_failure:
            raise ConnectionError(f"Broker rejected connection: {rc}")
        client.subscribe([(name, 1) for name in topics])

    client.on_connect = on_connect
    client.connect_timeout = 5
    client.connect(broker.get("host", "127.0.0.1"), broker.get("port", 1883))
    return client


def _ping_status(payload: bytes | bytearray, codec: str) -> tuple[bool, str] | None:
    reply = _decode(payload, codec)
    if not isinstance(reply, dict) or reply.get("event") != "service_ping_reply":
        return None
    if reply.get("controller_connected") is not True:
        return False, "Bridge online, controller disconnected. Check UART wiring and baud rate."
    if reply.get("runtime_synchronized") is not True or reply.get("bootstrap_phase") != "synced":
        return False, "Controller connected but still synchronizing. Check bootstrap and codec."
    return True, "Controller synchronized. Check Homie readiness, topology and state mirror."


def _failure_reason(mirror: Mirror | None, codec: str, reason: str) -> str:
    if mirror is not None:
        return mirror.problem(codec) or reason
    return reason


def verify(
    config: Path, service: str, topic: str, codec: str, mirror: Mirror | None = None
) -> bool:
    """Subscribe before pinging. Retry while the controller completes bootstrap."""
    client = _connect(config, [topic, *(mirror.topics() if mirror else [])])
    subscribed = False
    sent = False
    healthy = False
    reason = "No fresh PING reply. Check the broker, bridge ID and codec."

    def on_subscribe(
        _client: mqtt.Client,
        _: object,
        _mid: int,
        codes: list[ReasonCode],
        _props: Properties | None,
    ) -> None:
        nonlocal subscribed
        if not codes or any(code.is_failure for code in codes):
            raise ConnectionError("Broker rejected the bridge diagnostic subscription")
        subscribed = True

    def on_message(_client: mqtt.Client, _: object, message: mqtt.MQTTMessage) -> None:
        nonlocal healthy, reason
        if sent and not message.retain and message.topic == topic:
            healthy, reason = _ping_status(message.payload, codec) or (healthy, reason)
        elif mirror is not None and message.topic != topic:
            mirror.values[message.topic] = bytes(message.payload)

    client.on_subscribe = on_subscribe
    client.on_message = on_message
    ping = msgpack.packb({"p": 5}) if codec == "msgpack" else b'{"p":5}'
    try:
        deadline = time.monotonic() + _PROBE_SECONDS
        next_ping = 0.0
        while time.monotonic() < deadline:
            if client.loop(timeout=0.25) != mqtt.MQTT_ERR_SUCCESS:
                raise ConnectionError("Lost connection during bridge verification")
            if healthy and (mirror is None or mirror.matches(codec)):
                return True
            if subscribed and time.monotonic() >= next_ping:
                sent = client.publish(service, ping, qos=1).rc == mqtt.MQTT_ERR_SUCCESS
                next_ping = time.monotonic() + 3
        sys.stderr.write(
            f"{topic}: {_failure_reason(mirror if healthy else None, codec, reason)}\n"
        )
        return False
    finally:
        client.disconnect()


def verify_device(config: Path, deployment: Path, key: str, mode: str) -> bool:
    """Use the same generated device identity, codec and topics as the firmware."""
    stack = json.loads(deployment.read_text(encoding="utf-8"))
    bridge = stack["bridge"]["devices"][key]
    topics = bridge["topics"]
    name = bridge["deviceName"]
    mirror = None
    if mode == "mirror":
        controller = next(c for c in stack["controllers"].values() if c["deviceName"] == name)
        mirror = Mirror(
            name,
            f"{stack['homieBasePath'].rstrip('/')}/{name}",
            topics["conf"],
            topics["state"],
            {node["id"] for node in controller["actuators"]},
        )
    return verify(config, topics["service"], topics["bridge"], stack["protocol"], mirror)


if __name__ == "__main__":
    try:
        if not verify_device(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4]):
            sys.exit(
                f"Timed out verifying {sys.argv[4]} for {sys.argv[3]} "
                f"after {_PROBE_SECONDS} seconds"
            )
    except (KeyError, OSError, ValueError) as exc:
        sys.exit(f"Bridge verification failed: {exc}")
