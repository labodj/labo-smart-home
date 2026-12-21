"""Small optional prompts that produce ordinary, editable TOML, without guessing wiring."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field

from .cli_runtime import platformio_invocation
from .controller_contract import HOMIE_DEVICE_ID
from .errors import StackConfigError
from .parser import BOARD_ID, MAX_SERIAL_PIN, valid_broker_host
from .render_common import slug
from .scaffold_templates import DEVICES_HEADER, BridgeHardware, stack_template

MAX_PORT = 65535
_SEARCH_LIMIT = 10


@dataclass(frozen=True)
class Starter:
    """Keep the one-time setup choices separate from the installed project."""

    devices: str
    stack: str | None
    hardware: BridgeHardware = field(default_factory=BridgeHardware)
    annotated: bool = False


def _search_boards(query: str) -> None:
    """Search the installed PlatformIO catalog only when the user asks."""
    command = platformio_invocation()
    if not command:
        sys.stdout.write("Install PlatformIO to search, or type the board ID directly.\n")
        return
    try:
        result = subprocess.run(  # noqa: S603 - fixed arguments, no user input
            [*command, "boards", "--installed", "--json-output"],
            capture_output=True,
            check=True,
            timeout=15,
        )
        boards = json.loads(result.stdout)
        if not isinstance(boards, list):
            boards = []
    except (OSError, ValueError, subprocess.SubprocessError):
        sys.stdout.write("Could not read the installed board catalog. Type the board ID.\n")
        return
    matches = [
        f"{board['id']}  {board['name']}"
        for board in boards
        if isinstance(board, dict)
        and board.get("id")
        and board.get("name")
        and board.get("platform") == "espressif32"
        and isinstance(board.get("frameworks"), list)
        and "arduino" in board["frameworks"]
        and query.casefold() in f"{board['id']} {board['name']} {board.get('mcu', '')}".casefold()
    ]
    if not matches:
        sys.stdout.write("No installed match. You can still enter an ID from pioarduino.\n")
        return
    sys.stdout.write("\n".join(matches[:_SEARCH_LIMIT]) + "\n")
    if len(matches) > _SEARCH_LIMIT:
        sys.stdout.write(
            f"{len(matches)} matches. Narrow the search with ? and part of the name.\n"
        )


def _board(ask: Callable[[str], str]) -> BridgeHardware:
    default = BridgeHardware()
    while True:
        board = ask(f"Bridge board ID [{default.board}] or ? to search (e.g. ?s3): ").strip()
        board = board or default.board
        if board.startswith("?"):
            _search_boards(board[1:].strip())
        elif BOARD_ID.fullmatch(board):
            break
        else:
            sys.stdout.write("Enter the PlatformIO board ID, for example esp32dev.\n")

    example = f"{default.rx},{default.tx}" if board in {default.board, "esp32dev"} else ""
    prompt = "Pins wired on the Bridge in RX,TX order" + (f" [{example}]" if example else "")
    while True:
        answer = ask(prompt + ": ").strip() or example
        match = re.fullmatch(r"([0-9]{1,3})[ ,]+([0-9]{1,3})", answer)
        if match:
            rx, tx = map(int, match.groups())
            if rx != tx and max(rx, tx) <= MAX_SERIAL_PIN:
                sys.stdout.write(f"Bridge {board} | RX {rx}, TX {tx}. Check the board pinout.\n")
                return BridgeHardware(board, rx, tx)
        sys.stdout.write("Enter two distinct pin numbers separated by a comma. Check the wiring.\n")


def _network(ask: Callable[[str], str], selected: list[str]) -> str:
    stack = stack_template(selected)
    question = "MQTT broker host/IP for verification and OTA (Enter to skip): "
    host = ask(question).strip()
    while host and not valid_broker_host(host):
        sys.stdout.write("Enter only a host or IP, e.g. mqtt.local or ::1. Port comes next.\n")
        host = ask(question).strip()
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
        stack += "\n[broker]\n"
        stack += f"host = {json.dumps(host, ensure_ascii=False)}\nport = {int(port)}\n"
        if username:
            # TOML accepts Unicode scalars, not JSON's surrogate-pair escapes.
            stack += f"username = {json.dumps(username, ensure_ascii=False)}\n"
            stack += 'password_env = "LSH_OTA_PASSWORD"\n'
    return stack


class _BackError(Exception):
    """Repeat the dialogue up to the preceding answer."""


def _yes(ask: Callable[[str], str], question: str, *, default: bool = False) -> bool:
    while True:
        answer = ask(question + (" [Y/n]: " if default else " [y/N]: ")).lower().strip()
        if answer in ("", "yes", "y", "no", "n"):
            return default if not answer else answer.startswith("y")
        sys.stdout.write("Enter y or n.\n")


def install_generator() -> bool:
    """Keep downloads optional when the firmware build is deferred."""
    try:
        return _yes(input, "Install the Core generator with PlatformIO and prepare files now?")
    except EOFError:
        return False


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
        pattern = r"[a-z][a-z0-9_-]{0,31}" if controller else r"[a-z][a-z0-9_]{0,31}"
        if value in used:
            sys.stdout.write(f"Name '{value}' is already in use. Choose another name.\n")
        elif controller and value == "all":
            sys.stdout.write("Choose another name. 'all' targets every Bridge for OTA updates.\n")
        elif controller and _profile_collision(value, used):
            sys.stdout.write(
                "Overlapping PlatformIO profiles or Core names. Change a letter or digit.\n"
            )
        elif re.fullmatch(pattern, value):
            return value
        else:
            allowed = "a-z, 0-9, _ and -" if controller else "a-z, 0-9 and _"
            sys.stdout.write(f"Start with a lowercase letter. Use {allowed} (32 max).\n")


def _profile_collision(value: str, used: set[str]) -> bool:
    # The Core folds runs of punctuation into one underscore in C++ macros.
    def macro(key: str) -> str:
        return re.sub(r"[^A-Za-z0-9]+", "_", key).strip("_").upper()

    candidate = slug(value)
    return any(
        macro(value) == macro(name)
        or candidate == slug(name) + "_debug"
        or slug(name) == candidate + "_debug"
        for name in used
    )


def _public_names(
    ask: Callable[[str], str], names: list[str], selected: list[str]
) -> dict[str, str]:
    """Reserve local names so adding the next Bridge will not create a duplicate ID."""
    result = {key: key for key in names if HOMIE_DEVICE_ID.fullmatch(key)}
    for key in selected:
        if key in result:
            continue
        while True:
            name = ask(f"Homie device ID for {key} (1-32 lowercase letters, digits or -): ").strip()
            if HOMIE_DEVICE_ID.fullmatch(name) and name not in result.values():
                result[key] = name
                break
            sys.stdout.write("Choose a valid, distinct Homie device ID.\n")
    return result


def _pin(ask: Callable[[str], str], prefix: str, used: set[str]) -> str:
    free = [f"{prefix}{i}" for i in range(_PIN_COUNT) if f"{prefix}{i}" not in used]
    while True:
        prompt = f"Pin ({prefix}0 to {prefix}9) [{free[0]}]: "
        value = ask(prompt).strip().upper() or free[0]
        if re.fullmatch(prefix + "[0-9]", value) and value not in used:
            used.add(value)
            return value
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
            used = set(relays) | set(inputs)
            default = "wall_button" if not inputs and "wall_button" not in used else ""
            button = _name(ask, f"[4/6] {name} | button", used, default)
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
            output = _name(ask, f"[3/6] {name} | relay", set(relays), "" if relays else "light")
            relays[output] = _pin(ask, "R", pins)
            if len(relays) == _PIN_COUNT or not _yes(ask, "Add another relay?"):
                break
    return outputs


def _bridge_selection(ask: Callable[[str], str], names: list[str]) -> list[str]:
    prompt = "[6/6] Add an ESP32 Bridge for MQTT?"
    if len(names) == 1:
        return names if _yes(ask, prompt) else []
    numbered = {str(i): key for i, key in enumerate(names, 1)}
    sys.stdout.write(", ".join(f"{i} = {key}" for i, key in numbered.items()) + "\n")
    while True:
        answer = ask(prompt + " [y = all, N = none, or names/numbers separated by commas]: ")
        answer = answer.strip().lower()
        if answer in {"y", "yes"}:
            return names
        if answer in {"", "n", "no"}:
            return []
        keys = [numbered.get(item, item) for item in map(str.strip, answer.split(","))]
        if len(set(keys)) == len(keys) and set(keys) <= set(names):
            return keys
        sys.stdout.write(f"Choose from {', '.join(names)}. Enter y for all or n for none.\n")


def _collect(ask: Callable[[str], str], *, annotated: bool) -> Starter:
    if not _yes(ask, "[1/6] Controller | use a Controllino Maxi?", default=True):
        raise StackConfigError(
            "The wizard supports Controllino Maxi. For Arduino Mega 2560, Uno or Nano, "
            "choose a standalone Core project. For an ESP32 Bridge, choose the Bridge project. "
            "See https://github.com/labodj/labo-smart-home/blob/main/"
            "GETTING_STARTED.md#other-starting-points"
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
    sys.stdout.write("[5/6] Review local actions\n")
    for name in names:
        sys.stdout.write(
            f"{name} relays: " + ", ".join(f"{k} ({v})" for k, v in outputs[name].items()) + "\n"
        )
        for button, (pin, relay) in buttons[name].items():
            sys.stdout.write(f"  {button} ({pin}) -> {relay} ({outputs[name][relay]})\n")
    stack = None
    hardware = BridgeHardware()
    public_names: dict[str, str] = {}
    if selected := _bridge_selection(ask, names):
        public_names = _public_names(ask, names, selected)
        hardware = _board(ask)
        stack = _network(ask, selected if selected != names else [])
        sys.stdout.write("Provision Wi-Fi and MQTT on each ESP32 separately.\n")
        sys.stdout.write(stack.partition("\n[broker]\n")[2] or "Verification and OTA skipped.\n")
    else:
        sys.stdout.write("Local Core only. You can add a Bridge later.\n")
    annotated = annotated or _yes(ask, "Include commented options for local development?")
    if not _yes(ask, "Create this installation?", default=True):
        raise StackConfigError("Cancelled before writing files.")
    return Starter(_devices_toml(outputs, buttons, public_names), stack, hardware, annotated)


def _devices_toml(
    outputs: dict[str, dict[str, str]],
    buttons: dict[str, dict[str, tuple[str, str]]],
    public_names: dict[str, str],
) -> str:
    # Let the core allocate and lock public IDs on the first build.
    lines = [DEVICES_HEADER.rstrip()]
    for name, relays in outputs.items():
        lines.append(f'[devices.{name}]\nname = "{public_names.get(name, name)}"')
        for relay, pin in relays.items():
            lines.append(f'[devices.{name}.actuators.{relay}]\npin = "{pin}"')
        for button, (pin, target) in buttons[name].items():
            lines.append(f'[devices.{name}.buttons.{button}]\npin = "{pin}"\nshort = "{target}"')
    return "\n\n".join(lines) + "\n"


def guided_config(*, annotated: bool = False) -> Starter:
    """Replay earlier answers on Back so dependent choices are rebuilt consistently."""
    sys.stdout.write(
        "Welcome to Labo Smart Home! Press Enter for the value in brackets.\n"
        "Check the example pins against your board. Use :back to revise or :quit to cancel.\n"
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
            return _collect(ask, annotated=annotated)
        except _BackError:
            continue
