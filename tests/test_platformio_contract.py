"""Use the real Core exporter and the generated PlatformIO environments without hardware."""

from pathlib import Path

import pytest

from lsh_stack_config import cli

_TOOL = Path(__file__).parents[2] / "lsh-core/tools/generate_lsh_static_config.py"


@pytest.fixture
def stack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep local overrides in a separate fragment loaded after the generated profiles."""
    root = tmp_path / "House [1]"
    monkeypatch.setenv("LSH_CORE_TOOL", str(_TOOL))
    assert cli.main(["new", str(root), "--bridge"]) == 0
    monkeypatch.chdir(root)
    return root


@pytest.mark.parametrize(
    "case",
    [
        (
            "bridge",
            "lsh_bridge_release",
            'build_flags = ${env.build_flags}\n  -D CONFIG_MQTT_TOPIC_INPUT=\\"other\\"',
            "CONFIG_MQTT_TOPIC_INPUT",
        ),
        (
            "bridge",
            "lsh_bridge_debug",
            "build_flags = ${env.build_flags}\n  -D CONFIG_MSG_PACK_MQTT",
            "CONFIG_MSG_PACK_MQTT",
        ),
        (
            "bridge",
            "local",
            "flags = -D CONFIG_ARDCOM_SERIAL_TX_PIN=4",
            "CONFIG_ARDCOM_SERIAL_TX_PIN",
        ),
        (
            "bridge",
            "local",
            "flags = -D CONFIG_ARDCOM_SERIAL_BAUD=9600",
            "CONFIG_ARDCOM_SERIAL_BAUD",
        ),
        ("bridge", "local", "flags = -U CONFIG_MSG_PACK_ARDUINO", "CONFIG_MSG_PACK_ARDUINO"),
        ("bridge", "env", "build_unflags = -DCONFIG_MSG_PACK_ARDUINO", "CONFIG_MSG_PACK_ARDUINO"),
        ("bridge", "local", "flags = -D CONFIG_MAX_BUTTONS=0", "CONFIG_MAX_BUTTONS"),
        (
            "bridge",
            "local",
            "flags = ${experiments.flags}\n[experiments]\nflags = '-DCONFIG_MQTT_QOS_STATE=0'",
            "CONFIG_MQTT_QOS_STATE",
        ),
        (
            "bridge",
            "env:bridge_release",
            "build_flags = ${env.build_flags}",
            "CONFIG_MQTT_TOPIC_BASE",
        ),
        ("bridge", "lsh_stack_bridge_wide", "build_flags = -Wextra", "CONFIG_MQTT_TOPIC_BASE"),
        ("core", "local", "flags = -D CONFIG_COM_SERIAL_BAUD=9600", "CONFIG_COM_SERIAL_BAUD"),
        ("core", "common_debug", "build_flags = -UCONFIG_MSG_PACK", "CONFIG_MSG_PACK"),
    ],
)
def test_incompatible_environment_is_rejected_before_writing(
    stack: Path,
    case: tuple[str, str, str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Changing an inherited setting must not replace the last known deployment."""
    project, section, option, name = case
    override = stack / project / "platformio.local.dev.ini"
    override.write_text(f"[{section}]\n{option}\n")
    before = {p: p.stat().st_mtime_ns for p in stack.rglob("*") if p.is_file()}
    capsys.readouterr()
    for args in (["generate"], ["check", "--generated"], ["doctor", "--strict"]):
        assert cli.main(args) != 0
        out = capsys.readouterr()
        assert name in out.out + out.err
    assert before == {p: p.stat().st_mtime_ns for p in stack.rglob("*") if p.is_file()}


def test_local_diagnostics_and_independent_timers_remain_available(stack: Path) -> None:
    """Diagnostics and unused sections are outside the shared protocol contract."""
    (stack / "bridge/platformio.local.dev.ini").write_text(
        "[local]\nflags = -Wall -fstack-usage -D CONFIG_STATE_REFRESH_TIMEOUT_MS=900U\n"
        "[spare]\nbuild_flags = -D CONFIG_MQTT_TOPIC_INPUT=unused\n"
        "[lsh_bridge_debug]\nbuild_flags = ${env.build_flags}\n    -g3 -D TEST_HOOK\n"
        "extra_scripts = pre:scripts/my-trace.py\n"
    )
    (stack / "core/platformio.local.ini").write_text("[local]\nflags = -D LSH_DEBUG -Wextra\n")
    for args in (["generate"], ["check", "--generated"], ["doctor", "--strict"]):
        assert cli.main(args) == 0


def test_external_build_flags_are_checked(stack: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """PlatformIO also merges flags from the environment."""
    monkeypatch.setenv("PLATFORMIO_BUILD_FLAGS", "-DCONFIG_MQTT_TOPIC_EVENTS=bad")
    assert cli.main(["generate", "--config", str(stack / "lsh_stack.toml")]) == 2
