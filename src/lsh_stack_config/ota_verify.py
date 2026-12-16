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


MAX_BYTE = 255
# Verify the wire constants before sending any command to the group.
WIRE_V3 = {"major": 3, "deviceDetails": 1, "actuatorsState": 2, "ping": 5}


def _packed_bits(state: object, count: int) -> int | None:
    if (
        not isinstance(state, dict)
        or type(state.get("p")) is not int
        or state.get("p") != WIRE_V3["actuatorsState"]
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
        if (
            not isinstance(details, dict)
            or type(details.get("p")) is not int
            or details["p"] != WIRE_V3["deviceDetails"]
        ):
            return "Invalid controller details payload."
        if type(details.get("v")) is not int or details["v"] != WIRE_V3["major"]:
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


@dataclass
class Probe:
    """A service PING is broadcast. Only this device's reply can satisfy its check."""

    service: str
    reply: str
    mirror: Mirror | None = None
    healthy: bool = False
    reason: str = "No fresh PING reply. Check the broker, bridge ID and codec."

    def receive(self, message: mqtt.MQTTMessage, codec: str, *, sent: bool) -> None:
        """Only accept live replies after our PING. A retained state snapshot is useful."""
        if message.topic != self.reply:
            if self.mirror:
                self.mirror.values[message.topic] = bytes(message.payload)
        elif sent and not message.retain and (status := _ping_status(message.payload, codec)):
            self.healthy, self.reason = status

    def problem(self, codec: str) -> str | None:
        """Report a missing or unhealthy reply before checking the state snapshot."""
        if not self.healthy:
            return self.reason
        return self.mirror.problem(codec) if self.mirror else None


def _subscriptions(probes: list[Probe]) -> dict[str, Probe]:
    """Route replies and retained mirrors in constant time, without ambiguous ownership."""
    topics: dict[str, Probe] = {}
    for probe in probes:
        for topic in [probe.reply, *(probe.mirror.topics() if probe.mirror else [])]:
            if topic in topics:
                raise ValueError(f"Duplicate diagnostic topic: {topic}")
            topics[topic] = probe
    return topics


def _publish_ping(client: mqtt.Client, services: list[str], ping: bytes) -> None:
    for service in services:
        if client.publish(service, ping, qos=1).rc != mqtt.MQTT_ERR_SUCCESS:
            raise ConnectionError(f"Failed to publish PING on {service}")


def _run_probes(config: Path, probes: list[Probe], codec: str, *, retry: bool) -> None:
    topics = _subscriptions(probes)
    services = list(dict.fromkeys(probe.service for probe in probes))
    client = _connect(config, list(topics))
    subscribed = False
    sent = False
    pending = {probe.reply for probe in probes}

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
        probe = topics.get(message.topic)
        if probe is None:
            return
        probe.receive(message, codec, sent=sent)
        # Re-evaluate only this device, including a later regression while waiting for peers.
        if probe.problem(codec):
            pending.add(probe.reply)
        else:
            pending.discard(probe.reply)

    client.on_subscribe = on_subscribe
    client.on_message = on_message
    command = {"p": WIRE_V3["ping"]}
    ping = (
        msgpack.packb(command)
        if codec == "msgpack"
        else json.dumps(command, separators=(",", ":")).encode()
    )
    try:
        deadline = time.monotonic() + _PROBE_SECONDS
        next_ping = 0.0
        while pending and time.monotonic() < deadline:
            if client.loop(timeout=0.25) != mqtt.MQTT_ERR_SUCCESS:
                raise ConnectionError("Lost connection during bridge verification")
            if pending and subscribed and (not sent or (retry and time.monotonic() >= next_ping)):
                _publish_ping(client, services, ping)
                sent = True
                next_ping = time.monotonic() + 3
    finally:
        client.disconnect()


def verify(
    config: Path, service: str, topic: str, codec: str, mirror: Mirror | None = None
) -> bool:
    """After an upload the controller may still be booting, so poll until ready."""
    probe = Probe(service, topic, mirror)
    _run_probes(config, [probe], codec, retry=True)
    if problem := probe.problem(codec):
        sys.stderr.write(f"{topic}: {problem}\n")
        return False
    return True


def _targets(deployment: Path, keys: list[str], mode: str) -> tuple[str, list[Probe]]:
    stack = json.loads(deployment.read_text(encoding="utf-8"))
    if not isinstance(stack, dict) or stack.get("schema") != "lsh-stack-config/v2":
        raise ValueError("Run generate to create an lsh-stack-config/v2 deployment.")
    wire = stack.get("wire")
    if not isinstance(wire, dict) or any(
        type(wire.get(key)) is not int or wire[key] != value for key, value in WIRE_V3.items()
    ):
        raise ValueError("Unsupported wire protocol manifest. Update the launcher.")
    options = stack["coordinator"]["options"]
    codec = options["protocol"]
    if codec not in ("json", "msgpack"):
        raise ValueError("Unsupported MQTT codec")
    probes = []
    for key in keys:
        controller = stack["controllers"][key]
        topics = controller["topics"]
        mirror = None
        if mode == "mirror":
            name = controller["deviceName"]
            mirror = Mirror(
                name,
                f"{options['homieBasePath']}{name}",
                topics["conf"],
                topics["state"],
                {node["id"] for node in controller["actuators"]},
            )
        service = options["serviceTopic"]
        probes.append(Probe(service, topics["bridge"], mirror))
    return codec, probes


def verify_device(config: Path, deployment: Path, key: str, mode: str) -> bool:
    """Check one controller after updating its Bridge."""
    codec, (probe,) = _targets(deployment, [key], mode)
    return verify(config, probe.service, probe.reply, codec, probe.mirror)


def verify_devices(config: Path, deployment: Path, keys: list[str]) -> bool:
    """Use one broker session and one request per service topic, even after a timeout."""
    codec, probes = _targets(deployment, keys, "mirror")
    _run_probes(config, probes, codec, retry=False)
    failures = []
    for index, (key, probe) in enumerate(zip(keys, probes, strict=True), 1):
        prefix = f"[{index}/{len(keys)}] {key}"
        if problem := probe.problem(codec):
            sys.stdout.write(f"{prefix}: {problem} Run bridge diagnose for this device.\n")
            failures.append(key)
        else:
            sys.stdout.write(f"{prefix}: connected, synchronized, Homie states match.\n")
    names = f" ({', '.join(failures)})" if failures else ""
    sys.stdout.write(f"Bridges needing attention: {len(failures)}/{len(keys)}{names}.\n")
    return not failures


def main(args: list[str]) -> int:
    """Verify a single controller or all requested mirrors."""
    match args:
        case [config, deployment, key, "fleet", *more]:
            return int(not verify_devices(Path(config), Path(deployment), [key, *more]))
        case [config, deployment, key, ("controller" | "mirror") as mode]:
            return int(not verify_device(Path(config), Path(deployment), key, mode))
        case _:
            raise ValueError("Expected broker file, deployment, device and verification mode")


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (KeyError, OSError, ValueError) as exc:
        sys.exit(f"Bridge verification failed: {exc}")
