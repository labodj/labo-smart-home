"""Small optional prompts that produce ordinary, editable TOML, without guessing wiring."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable

from .errors import StackConfigError
from .scaffold_templates import DEVICES_TEMPLATE, STACK_TEMPLATE

MAX_PORT = 65535


def interactive_config() -> tuple[str, str]:
    """Collect only supported hardware, controller names and non-secret MQTT settings."""
    sys.stdout.write("Supported stack: Controllino Maxi controllers + ESP32 DevKit bridges.\n")
    if input("Use this hardware? [Y/n]: ").strip().lower() not in ("", "y", "yes"):
        raise StackConfigError("other hardware needs a manually configured PlatformIO project")
    names = _device_names()
    while True:
        codec = input("MQTT payload codec [json/msgpack, default json]: ").strip() or "json"
        if codec in ("json", "msgpack"):
            break
        sys.stdout.write("Choose json or msgpack.\n")
    stack = _network(codec, input)
    devices = DEVICES_TEMPLATE.split("[devices.panel]", 1)[0]
    devices += "# Add your real actuator/button pins before flashing; no wiring is assumed.\n"
    for name in names:
        devices += f'\n[devices.{name}]\nname = "{name}"\n'
    sys.stdout.write(
        "No passwords saved and no I/O wiring assumed. Configure actual pins before flashing.\n"
    )
    return stack, devices


def _device_names() -> list[str]:
    while True:
        names = [
            value.strip()
            for value in (
                input("Device names, comma-separated [panel]: ").strip() or "panel"
            ).split(",")
        ]
        if len(set(names)) == len(names) and all(
            re.fullmatch(r"[a-z][a-z0-9]{0,31}", n) for n in names
        ):
            return names
        sys.stdout.write(
            "Use distinct names: a lowercase letter followed by lowercase letters/digits, max 32.\n"
        )


def _network(codec: str, ask: Callable[[str], str]) -> str:
    question = "MQTT broker host/IP for verification and OTA (Enter to skip): "
    host = ask(question).strip()
    while "@" in host or "/" in host or any(c.isspace() for c in host):
        sys.stdout.write("Use just a host or IP without credentials.\n")
        host = ask(question).strip()
    stack = STACK_TEMPLATE.replace('codec = "json"', f'codec = "{codec}"')
    if host:
        while True:
            port = ask("MQTT port [1883]: ").strip() or "1883"
            if (
                port.isascii()
                and port.isdecimal()
                and len(port) <= len(str(MAX_PORT))
                and 1 <= int(port) <= MAX_PORT
            ):
                break
            sys.stdout.write("Enter a port from 1 to 65535.\n")
        username = ask("MQTT username (blank: anonymous): ").strip()
        stack += "\n[deploy.bridge.ota]\n"
        stack += (
            f"broker_host = {json.dumps(host, ensure_ascii=False)}\nbroker_port = {int(port)}\n"
        )
        if username:
            # TOML accepts Unicode scalars, not JSON's surrogate-pair escapes.
            stack += f"broker_username = {json.dumps(username, ensure_ascii=False)}\n"
            stack += 'broker_password_env = "LSH_OTA_PASSWORD"\n'
    return stack


class _BackError(Exception):
    """Repeat the dialogue up to the preceding answer."""


def _yes(ask: Callable[[str], str], question: str, *, default: bool = False) -> bool:
    while True:
        answer = ask(question + (" [Y/n]: " if default else " [y/N]: ")).lower().strip()
        if answer in ("", "yes", "y", "no", "n"):
            return default if not answer else answer.startswith("y")
        sys.stdout.write("Enter y or n.\n")


def build_now() -> bool:
    """Offer compilation only after writing the installation."""
    try:
        return _yes(input, "Build the firmware now? This only compiles locally.")
    except EOFError:
        sys.stdout.write("\nProject created. Run setup from the project directory when ready.\n")
        return False


def _name(
    ask: Callable[[str], str],
    kind: str,
    used: set[str],
    default: str = "",
    *,
    controller: bool = False,
) -> str:
    prompt = f"{kind} name" + (f" [{default}]" if default else "")
    while True:
        value = ask(prompt + ": ").strip() or default
        pattern = r"[a-z][a-z0-9]{0,31}" if controller else r"[a-z][a-z0-9_]{0,31}"
        if value in used:
            sys.stdout.write(f"Name '{value}' is already in use. Choose another name.\n")
        elif re.fullmatch(pattern, value):
            return value
        else:
            allowed = "a-z and 0-9" if controller else "a-z, 0-9 and _"
            sys.stdout.write(f"Start with a lowercase letter. Use {allowed} (32 max).\n")


def _pin(ask: Callable[[str], str], prefix: str, used: set[str]) -> str:
    while True:
        value = ask(f"Pin ({prefix}0 to {prefix}9): ").strip().upper()
        if re.fullmatch(prefix + "[0-9]", value) and value not in used:
            used.add(value)
            return value
        free = [f"{prefix}{i}" for i in range(_PIN_COUNT) if f"{prefix}{i}" not in used]
        sys.stdout.write(f"Available pins on this controller: {', '.join(free)}.\n")


_PIN_COUNT = 10


def _buttons(
    ask: Callable[[str], str], outputs: dict[str, dict[str, str]]
) -> dict[str, dict[str, tuple[str, str]]]:
    buttons: dict[str, dict[str, tuple[str, str]]] = {}
    for name, relays in outputs.items():
        inputs = buttons[name] = {}
        options = list(relays)
        menu = "  ".join(f"{i}. {key} ({relays[key]})" for i, key in enumerate(options, 1))
        pins: set[str] = set()
        while True:
            button = _name(ask, f"[4/6] {name} — button", set(relays) | set(inputs))
            pin = _pin(ask, "A", pins)
            while True:
                choice = (
                    ask(f"Short press toggles which relay? {menu}\nSelect [1]: ").strip() or "1"
                )
                if choice in {str(i) for i in range(1, len(options) + 1)}:
                    break
                sys.stdout.write("Choose a number from the list.\n")
            inputs[button] = (pin, options[int(choice) - 1])
            if len(inputs) == _PIN_COUNT or not _yes(ask, "Add another button?"):
                break
    return buttons


def _relays(ask: Callable[[str], str], names: list[str]) -> dict[str, dict[str, str]]:
    outputs: dict[str, dict[str, str]] = {}
    for name in names:
        pins: set[str] = set()
        relays = outputs[name] = {}
        while True:
            output = _name(ask, f"[3/6] {name} — relay", set(relays))
            relays[output] = _pin(ask, "R", pins)
            if len(relays) == _PIN_COUNT or not _yes(ask, "Add another relay?"):
                break
    return outputs


def _collect(ask: Callable[[str], str]) -> tuple[str, str]:
    if not _yes(
        ask, "[1/6] Hardware — Controllino Maxi and ESP32 DevKit. Use this pair?", default=True
    ):
        raise StackConfigError(
            "Other boards need custom PlatformIO settings. See HARDWARE_OVERVIEW.md."
        )
    names: list[str] = []
    while True:
        names.append(
            _name(ask, "[2/6] Controller", set(names), "" if names else "panel", controller=True)
        )
        if not _yes(ask, "Add another controller?"):
            break

    outputs = _relays(ask, names)
    buttons = _buttons(ask, outputs)
    stack = STACK_TEMPLATE
    if _yes(ask, "[5/6] Configure MQTT for verification and future OTA updates?"):
        stack = _network("json", ask)
    sys.stdout.write(
        "[6/6] Review — MQTT uses JSON. Set up Wi-Fi and MQTT on each ESP32 separately.\n"
    )
    network = stack.partition("\n[deploy.bridge.ota]\n")[2]
    sys.stdout.write(network or "MQTT verification and OTA skipped.\n")
    for name in names:
        sys.stdout.write(
            f"{name} relays: " + ", ".join(f"{k} ({v})" for k, v in outputs[name].items()) + "\n"
        )
        for button, (pin, relay) in buttons[name].items():
            sys.stdout.write(f"  {button} ({pin}) -> {relay} ({outputs[name][relay]})\n")
    if not _yes(ask, "Create this installation?", default=True):
        raise StackConfigError("Cancelled before writing files.")
    return stack, _devices_toml(outputs, buttons)


def _devices_toml(
    outputs: dict[str, dict[str, str]], buttons: dict[str, dict[str, tuple[str, str]]]
) -> str:
    # Let the core allocate and lock public IDs on the first build.
    lines = [DEVICES_TEMPLATE.split("[devices.panel]", 1)[0].rstrip()]
    for name, relays in outputs.items():
        lines.append(f'[devices.{name}]\nname = "{name}"')
        for relay, pin in relays.items():
            lines.append(f'[devices.{name}.actuators.{relay}]\npin = "{pin}"')
        for button, (pin, target) in buttons[name].items():
            lines.append(f'[devices.{name}.buttons.{button}]\npin = "{pin}"\nshort = "{target}"')
    return "\n\n".join(lines) + "\n"


def guided_config() -> tuple[str, str]:
    """Replay earlier answers on Back so dependent choices are rebuilt consistently."""
    sys.stdout.write(
        "Welcome to Labo Smart Home! Enter :back to revise an answer or :quit to cancel.\n"
    )
    history: list[tuple[str, str]] = []
    index = 0

    def ask(prompt: str) -> str:
        nonlocal index
        if index < len(history):
            index += 1
            return history[index - 1][1]
        # Consecutive prompts for the same field are validation retries.
        # Only the accepted answer belongs in the replay for :back.
        if history and history[-1][0] == prompt:
            history.pop()
            index -= 1
        answer = input(prompt).strip()
        if answer == ":quit":
            raise StackConfigError("Cancelled before writing files.")
        if answer == ":back":
            if history:
                history.pop()
            raise _BackError
        history.append((prompt, answer))
        index += 1
        return answer

    while True:
        index = 0
        try:
            return _collect(ask)
        except _BackError:
            continue
