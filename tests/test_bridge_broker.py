"""Verify live service pings on a temporary loopback-only broker."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import msgpack
import paho.mqtt.client as mqtt
import pytest

from lsh_stack_config import ota_verify


@pytest.fixture(scope="module")
def local_port() -> Iterator[int]:
    """Start an isolated listener without using an installed broker configuration."""

    def unavailable(reason: str) -> None:
        if os.environ.get("CI") == "true":
            pytest.fail(reason)
        pytest.skip(reason)

    binary = shutil.which("mosquitto")
    if not binary:
        unavailable("Install mosquitto to run the isolated broker test")
    # Mosquitto 2 binds -p to loopback without reading a config under pytest's temp dir.
    help_text = subprocess.run(  # noqa: S603
        [binary, "-h"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False
    ).stdout
    if b"mosquitto version 2." not in help_text:
        unavailable("The loopback-only broker test requires Mosquitto 2.x")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with subprocess.Popen([binary, "-p", str(port)]) as broker:  # noqa: S603
        try:
            for _ in range(100):
                if broker.poll() is not None:
                    pytest.fail("Test broker exited")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                        break
                except OSError:
                    time.sleep(0.02)
            else:
                pytest.fail("Test broker unavailable")
            yield port
        finally:
            broker.terminate()


def _write_fleet(
    deployment: Path, names: dict[str, str], codec: str, prefix: str
) -> dict[str, dict[str, object]]:
    """One stack uses one service topic, shared by all of its controllers."""
    devices = {
        key: {
            "deviceName": name,
            "topics": {
                channel: f"{prefix}/{key}/{channel}" for channel in ("bridge", "state", "conf")
            },
            "actuators": [{"id": 7}],
        }
        for key, name in names.items()
    }
    stack = {
        "schema": "lsh-stack-config/v3",
        "wire": {"major": 3, "deviceDetails": 1, "actuatorsState": 2, "ping": 5},
        "controllers": devices,
        "coordinator": {
            "options": {
                "protocol": codec,
                "homieBasePath": f"{prefix}/home/5/",
                "serviceTopic": f"{prefix}/service/0",
            }
        },
    }
    deployment.write_text(json.dumps(stack))
    return devices


def _pool_second_stack(deployment: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Feed the verifier probes from two installations on the same local broker.
    other = deployment.with_name("second.json")
    other.write_text(deployment.read_text().replace("/service/0", "/service/1"))
    targets = ota_verify._targets  # noqa: SLF001 - exercise real decoding for each group

    def pooled(path: Path, requested: list[str], mode: str) -> tuple[str, list[ota_verify.Probe]]:
        codec, first = targets(path, requested, mode)
        _, second = targets(other, requested, mode)
        first[1::2] = second[1::2]
        return codec, first

    monkeypatch.setattr(ota_verify, "_targets", pooled)


@pytest.mark.parametrize(
    "scenario", [("json", 1, False), ("msgpack", 1, False), ("msgpack", 2, True)]
)
def test_verify_bridge(
    local_port: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    scenario: tuple[str, int, bool],
) -> None:
    """One reply per device is mandatory, including when a peer only has retained data."""
    config = tmp_path / "broker.json"
    config.write_text(json.dumps({"broker": {"host": "127.0.0.1", "port": local_port}}))
    deployment = tmp_path / "stack.json"
    monkeypatch.setattr(ota_verify, "_PROBE_SECONDS", 2)
    codec, groups, stale = scenario
    prefix = f"{codec}-{groups}"
    keys = [f"panel{i}" for i in range(6)]
    names = {key: f"room-{i}" for i, key in enumerate(keys)}
    devices = _write_fleet(deployment, names, codec, prefix)
    if groups > 1:
        _pool_second_stack(deployment, monkeypatch)

    def encode(data: object) -> bytes:
        return msgpack.packb(data) if codec == "msgpack" else json.dumps(data).encode()

    reply = encode(
        {
            "event": "service_ping_reply",
            "controller_connected": True,
            "runtime_synchronized": True,
            "bootstrap_phase": "synced",
        }
    )
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    connect = Mock(wraps=mqtt.Client)
    monkeypatch.setattr(mqtt, "Client", connect)
    ready = Event()
    requests = []

    def respond(_: mqtt.Client, _data: object, msg: mqtt.MQTTMessage) -> None:
        requests.append((msg.topic, bytes(msg.payload)))
        for i, key in reversed(list(enumerate(keys))):
            topics = devices[key]["topics"]
            if msg.topic == f"{prefix}/service/{i % groups}" and not (stale and key == "panel2"):
                client.publish(topics["bridge"], reply)

    client.on_message = respond
    client.on_subscribe = lambda *_: ready.set()
    client.connect("127.0.0.1", local_port)
    client.loop_start()
    try:
        client.subscribe(f"{prefix}/service/+")
        assert ready.wait(3)
        for key, name in names.items():
            topics = devices[key]["topics"]
            snapshots = {
                f"{prefix}/home/5/{name}/$state": b"ready",
                f"{prefix}/home/5/{name}/7/state": b"true",
                topics["conf"]: encode({"p": 1, "v": 3, "n": name, "a": [7]}),
                topics["state"]: encode({"p": 2, "s": [1]}),
                topics["bridge"]: reply,
            }
            for topic, value in snapshots.items():
                client.publish(topic, value, qos=1, retain=True).wait_for_publish(2)
        assert ota_verify.main([str(config), str(deployment), keys[0], "fleet", *keys[1:]]) == int(
            stale
        )
        connect.assert_called_once()
        expected = msgpack.packb({"p": 5}) if codec == "msgpack" else b'{"p":5}'
        assert sorted(requests) == [(f"{prefix}/service/{i}", expected) for i in range(groups)]
        report = capsys.readouterr().out
        assert report.count("Homie states match") == 6 - int(stale)
        if stale:
            assert "panel2: No fresh PING reply" in report
            assert "Bridges needing attention: 1/6 (panel2)" in report
    finally:
        client.disconnect()
        client.loop_stop()
