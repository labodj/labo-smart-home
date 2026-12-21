"""Exercise the documented coordinator commands without connecting to a broker."""

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
coordinator = Path(
    os.environ.get(
        "LSH_COORDINATOR_CLI", root / "node_modules/labo-smart-home-coordinator/dist/cli.js"
    )
)
logic_root = os.environ.get("LSH_LOGIC_ROOT")

# Use the same Core revision as the example TOMLs, even if a stale
# PlatformIO installation is present under the multi-device example.
core_tool = root.parent / "lsh-core/tools/generate_lsh_static_config.py"

# Preserve the examples' relative path to the sibling lsh-core checkout.
with TemporaryDirectory() as work:
    examples = Path(work) / "labo-smart-home/examples"
    examples.mkdir(parents=True)
    inputs = Path("lsh-core/examples/multi-device-project")
    (Path(work) / inputs).mkdir(parents=True)
    for config in (root.parent / inputs).glob("lsh_devices*.toml"):
        shutil.copy(config, Path(work) / inputs)
    deployments = []
    for name in ("minimal", "network-clicks", "complete"):
        source = root / "examples" / f"lsh_stack.{name}.toml"
        shutil.copy(source, examples)
        subprocess.run(
            ["lsh-stack", "generate", "--config", source.name],
            cwd=examples,
            env={**os.environ, "LSH_CORE_TOOL": str(core_tool)},
            check=True,
        )
        generated = examples / "generated"
        guide = (generated / "README.generated.md").read_text(encoding="utf-8")
        (command,) = [
            shlex.split(line) for line in guide.splitlines() if line.endswith(" --validate-config")
        ]
        assert command[:3] == ["npx", "labo-smart-home-coordinator", "--stack"]
        assert shlex.join(command[:-1]) in guide.splitlines()
        assert "--broker" not in command
        report = subprocess.run(
            [
                "node",
                coordinator,
                *command[2:],
                "--print-effective-config",
                "--explain-subscriptions",
            ],
            cwd=examples,
            check=True,
            text=True,
            capture_output=True,
        )
        parsed = json.loads(report.stdout)
        stack = json.loads((generated / "lsh-stack-config.json").read_text(encoding="utf-8"))
        assert stack["schema"] == "lsh-stack-config/v3"
        assert parsed["valid"]
        if name == "network-clicks":
            options = parsed["effectiveConfig"]["coordinatorOptions"]
            assert options["clickTimeout"] == 0.25
            assert options["protocol"] == "msgpack"
            assert options["lshBasePath"] == "house/"
        expected = dict(stack["coordinator"]["options"])
        qos = expected["subscriptionQos"]
        topics = {}
        for controller in stack["controllers"].values():
            for channel, topic in controller["topics"].items():
                if channel != "input":
                    topics[topic] = qos[channel]
            lifecycle = expected["homieBasePath"] + controller["deviceName"] + "/$state"
            topics[lifecycle] = qos["homieState"]
        assert len(parsed["subscriptions"]) == len(topics)
        assert {item["topic"]: item["qos"] for item in parsed["subscriptions"]} == topics
        assert parsed["effectiveConfig"]["systemConfig"] == stack["coordinator"]["systemConfig"]
        expected.pop("otherActorsTopic", None)  # Owned by the MQTT adapter.
        assert parsed["effectiveConfig"]["coordinatorOptions"] == expected
        flow = json.loads((generated / "node-red-flow.json").read_text(encoding="utf-8"))
        system = stack["coordinator"]["systemConfig"]
        (logic,) = [node for node in flow if node["type"] == "lsh-logic"]
        assert json.loads(logic["systemConfigJson"]) == system
        assert [node["disabled"] for node in flow if node["type"] == "tab"] == [True]
        assert [node["broker"] for node in flow if node["type"] in ("mqtt in", "mqtt out")] == [
            "",
            "",
        ]
        assert logic["subscriptionQos"] == expected["subscriptionQos"]
        deployments.append(str(generated.rename(examples / name)))

    if logic_root:
        # The editor alone misses differences between the candidate and the locked runtime.
        subprocess.run(
            [shutil.which("npm") or "npm", "test"],
            cwd=logic_root,
            check=True,
            env={**os.environ, "LSH_GENERATED_DIRS": json.dumps(deployments)},
        )
