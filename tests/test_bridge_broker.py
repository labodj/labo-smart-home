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


@pytest.mark.parametrize("case", ["healthy", "retained"])
def test_verify_bridge(
    local_port: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """A retained good reply or stale mirror cannot replace a live synchronized bridge."""
    config = tmp_path / "broker.json"
    config.write_text(json.dumps({"broker": {"host": "127.0.0.1", "port": local_port}}))
    monkeypatch.setattr(ota_verify, "_PROBE_SECONDS", 1)
    reply = {
        "event": "service_ping_reply",
        "controller_connected": True,
        "runtime_synchronized": True,
        "bootstrap_phase": "synced",
    }
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    ready = Event()
    messages = []

    def respond(_: mqtt.Client, _data: object, msg: mqtt.MQTTMessage) -> None:
        messages.append(bytes(msg.payload))
        if case != "retained":
            client.publish("reply", json.dumps(reply))

    client.on_message = respond
    client.on_subscribe = lambda *_: ready.set()
    client.connect("127.0.0.1", local_port)
    client.loop_start()
    try:
        client.subscribe("service")
        assert ready.wait(3)
        snapshots = {
            "home/panel/$state": "ready",
            "home/panel/1/state": "true",
            "conf": json.dumps({"p": 1, "v": 3, "n": "panel", "a": [1]}),
            "state": json.dumps({"p": 2, "s": [1]}),
            "reply": json.dumps(reply),
        }
        for topic, value in snapshots.items():
            client.publish(topic, value, qos=1, retain=True).wait_for_publish(2)
        mirror = ota_verify.Mirror("panel", "home/panel", "conf", "state", {1})
        assert ota_verify.verify(config, "service", "reply", "json", mirror) == (case == "healthy")
        assert messages == [b'{"p":5}']
    finally:
        client.disconnect()
        client.loop_stop()
