"""Generate the importable Node-RED flow for a composed stack."""

from __future__ import annotations

from .models import JsonObject
from .render_common import json_object


def render_node_red_flow(stack: JsonObject) -> list[JsonObject]:
    """A disabled, importable flow; broker and credentials remain editor-owned."""
    node_config = json_object(json_object(stack["nodeRed"])["lshLogic"])
    tab = "lsh-stack-flow"
    # Dynamic subscriptions use output four of the existing node; raw buffers work
    # with both JSON and MessagePack and preserve the Homie text messages intact.
    nodes: list[JsonObject] = [
        {
            "id": tab,
            "type": "tab",
            "label": "LSH Stack",
            "disabled": True,
            "info": "Select a broker in both MQTT nodes before enabling this flow.",
        },
        {
            "id": "lsh-stack-logic",
            "type": "lsh-logic",
            "z": tab,
            **node_config,
            "x": 380,
            "y": 180,
            "wires": [
                ["lsh-stack-out"],
                ["lsh-stack-other"],
                ["lsh-stack-alerts"],
                ["lsh-stack-in"],
                ["lsh-stack-debug"],
            ],
        },
        {
            "id": "lsh-stack-in",
            "type": "mqtt in",
            "z": tab,
            "name": "LSH / Homie",
            "topic": "",
            "qos": "1",
            "datatype": "buffer",
            "broker": "",
            "inputs": 1,
            "nl": False,
            "rap": True,
            "rh": 0,
            "x": 140,
            "y": 180,
            "wires": [["lsh-stack-logic"]],
        },
        {
            "id": "lsh-stack-out",
            "type": "mqtt out",
            "z": tab,
            "name": "LSH commands",
            "topic": "",
            "qos": "",
            "retain": "",
            "broker": "",
            "x": 680,
            "y": 80,
            "wires": [],
        },
    ]
    for key, label, y, active in (
        ("other", "Other actors", 140, True),
        ("alerts", "Alerts", 200, True),
        ("debug", "Diagnostics", 260, False),
    ):
        nodes.append(
            {
                "id": "lsh-stack-" + key,
                "type": "debug",
                "z": tab,
                "name": label,
                "active": active,
                "tosidebar": True,
                "console": False,
                "complete": "true",
                "targetType": "full",
                "x": 680,
                "y": y,
                "wires": [],
            }
        )
    return nodes
