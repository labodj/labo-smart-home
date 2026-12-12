"""Exercise the documented coordinator commands without connecting to a broker."""

import json
import shlex
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
coordinator = root / "node_modules/.bin/labo-smart-home-coordinator"

# Preserve the examples' relative path to the sibling lsh-core checkout.
with TemporaryDirectory(dir=root) as work:
    examples = Path(work)
    for name in ("minimal", "network-clicks", "complete"):
        source = root / "examples" / f"lsh_stack.{name}.toml"
        shutil.copy(source, examples)
        subprocess.run(["lsh-stack", "generate", "--config", source.name], cwd=examples, check=True)
        generated = examples / "generated"
        guide = (generated / "README.generated.md").read_text(encoding="utf-8")
        (command,) = [
            shlex.split(line) for line in guide.splitlines() if line.endswith(" --validate-config")
        ]
        assert command[:2] == ["npx", coordinator.name]
        assert shlex.join(command[:-1]) in guide.splitlines()
        subprocess.run([coordinator, *command[2:]], cwd=examples, check=True)
        flow = json.loads((generated / "node-red-flow.json").read_text(encoding="utf-8"))
        system = json.loads((generated / "system-config.json").read_text(encoding="utf-8"))
        (logic,) = [node for node in flow if node["type"] == "lsh-logic"]
        assert json.loads(logic["systemConfigJson"]) == system
        assert [node["disabled"] for node in flow if node["type"] == "tab"] == [True]
        assert [node["broker"] for node in flow if node["type"] in ("mqtt in", "mqtt out")] == [
            "",
            "",
        ]
        shutil.rmtree(generated)
