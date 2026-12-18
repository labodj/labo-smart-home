"""Verify the post-OTA gate against realistic MQTT callback sequences."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import msgpack
import pytest

from lsh_stack_config import ota_verify


def encode(data: object, codec: str) -> bytes:
    """Encode the same fixture for both MQTT profiles."""
    return msgpack.packb(data) if codec == "msgpack" else json.dumps(data).encode()


@pytest.mark.parametrize("codec", ["json", "msgpack"])
@pytest.mark.parametrize(
    "case",
    [
        "healthy",
        "retained",
        "wrong topic",
        "unsynced",
        "early",
        "malformed",
        "disconnected",
        "mismatch",
    ],
)
def test_probe_only_accepts_current_target(
    codec: str,
    case: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Only a live healthy reply received after sending the ping is sufficient."""
    client = Mock()
    monkeypatch.setattr(ota_verify, "_connect", lambda *_: client)
    ticks = iter(range(1000))
    monkeypatch.setattr(ota_verify.time, "monotonic", lambda: next(ticks))
    body = {
        "event": "service_ping_reply",
        "controller_connected": case != "disconnected",
        "runtime_synchronized": case != "unsynced",
        "bootstrap_phase": "synced",
    }
    payload = encode(body, codec)
    client.publish.return_value.rc = 0

    def loop(*, timeout: float) -> int:
        assert timeout > 0
        client.on_subscribe(client, None, 1, [SimpleNamespace(is_failure=False)], None)
        if case != "early" or not client.publish.called:
            client.on_message(
                client,
                None,
                SimpleNamespace(
                    retain=case == "retained",
                    topic="other" if case == "wrong topic" else "reply",
                    payload=b"?" if case == "malformed" else payload,
                ),
            )
        return 0

    client.loop.side_effect = loop
    mirror = None
    if case == "mismatch":
        mirror = ota_verify.Mirror("panel", "home/panel", "conf", "state", {7})
        mirror.values = {
            "home/panel/$state": b"ready",
            "home/panel/7/state": b"false",
            "conf": encode({"p": 1, "v": 3, "n": "panel", "a": [7]}, codec),
            "state": encode({"p": 2, "s": [1]}, codec),
        }
    assert ota_verify.verify(Path("unused"), "service", "reply", codec, mirror) == (
        case == "healthy"
    )
    error = capsys.readouterr().err
    if case == "disconnected":
        assert "controller disconnected" in error
    if case == "mismatch":
        assert "State mismatch for actuator 7" in error
    client.disconnect.assert_called_once()


@pytest.mark.parametrize("codec", ["json", "msgpack"])
def test_mirror_checks_each_bit_in_wire_order(codec: str) -> None:
    """Sparse IDs follow the published order, including beyond the first byte."""
    ids = [42, 3, 5, 6, 7, 8, 9, 10, 2]
    mirror = ota_verify.Mirror("panel", "home/panel", "conf", "state", set(ids))

    mirror.values = {
        f"home/panel/{node}/state": b"true" if node in {42, 2} else b"false" for node in ids
    }
    details = {"p": 1, "v": 3, "n": "panel", "a": ids}
    mirror.values.update(
        {
            "home/panel/$state": b"ready",
            "conf": encode(details, codec),
            "state": encode({"p": 2, "s": [1, 1]}, codec),
        }
    )
    assert mirror.matches(codec)
    mirror.values["state"] = encode({"p": 2.0, "s": [1, 1]}, codec)
    assert not mirror.matches(codec)
    for packed in ([1], [1, 3], [1, True], [1, 0]):
        mirror.values["state"] = encode({"p": 2, "s": packed}, codec)
        assert not mirror.matches(codec)
    mirror.values["state"] = encode({"p": 2, "s": [1, 1]}, codec)
    for change in ({"v": 3.0}, {"v": 2}, {"n": "other"}, {"a": [42] * 9}):
        mirror.values["conf"] = encode({**details, **change}, codec)
        assert not mirror.matches(codec)


@pytest.mark.parametrize("wire", [None, {}, {"major": 4}, {**ota_verify.WIRE_V3, "ping": 1}])
def test_incompatible_manifest_prevents_ping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wire: object
) -> None:
    """Never use a different wire revision's opcode to probe a controller."""
    deployment = tmp_path / "deployment.json"
    deployment.write_text(json.dumps({"schema": "lsh-stack-config/v3", "wire": wire}))
    connect = Mock()
    monkeypatch.setattr(ota_verify, "_connect", connect)
    with pytest.raises(ValueError, match="wire protocol"):
        ota_verify.verify_devices(tmp_path / "unused", deployment, ["demo"])
    connect.assert_not_called()
