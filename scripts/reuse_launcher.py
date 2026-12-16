"""Download only a full smoke-tested main artifact for the exact tag commit."""

import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import BadZipFile, ZipFile

LAUNCHER = "lsh-stack.pyz"


def api(endpoint: str) -> bytes:
    """Get metadata or the unmodified artifact archive from the same GitHub repository."""
    return subprocess.check_output(["gh", "api", endpoint], timeout=60)


def verified_launcher(repo: str, sha: str) -> bytes:
    """Fail closed. The workflow falls back to a clean build on every error."""
    base = f"repos/{repo}/actions"
    query = f"branch=main&event=push&head_sha={sha}&status=success&per_page=1"
    run = json.loads(api(f"{base}/workflows/ci.yml/runs?{query}"))["workflow_runs"][0]
    if not (
        run["repository"]["full_name"] == run["head_repository"]["full_name"] == repo
        and run["head_branch"] == "main"
        and run["event"] == "push"
        and run["status"] == "completed"
        and run["conclusion"] == "success"
        and run["head_sha"] == sha
        and run["path"] == ".github/workflows/ci.yml"
    ):
        raise ValueError("unexpected workflow provenance")

    name = f"launcher-{sha}"
    result = json.loads(api(f"{base}/runs/{run['id']}/artifacts?name={name}"))
    if len(result["artifacts"]) != 1:
        raise ValueError("expected exactly one matching workflow artifact")
    artifact = result["artifacts"][0]
    origin = artifact["workflow_run"]
    if (
        artifact["name"] != name
        or artifact["expired"]
        or origin["id"] != run["id"]
        or origin["head_sha"] != sha
        or origin["head_branch"] != "main"
        or origin["repository_id"] != run["repository"]["id"]
        or origin["head_repository_id"] != run["repository"]["id"]
    ):
        raise ValueError("missing or mismatched workflow artifact")
    archive = api(f"{base}/artifacts/{artifact['id']}/zip")
    if artifact["digest"] != "sha256:" + hashlib.sha256(archive).hexdigest():
        raise ValueError("artifact SHA-256 mismatch")
    with ZipFile(io.BytesIO(archive)) as bundle:
        if bundle.namelist() != [LAUNCHER]:
            raise ValueError("unexpected launcher archive layout")
        launcher = bundle.read(LAUNCHER)
    with ZipFile(io.BytesIO(launcher)) as app:
        required = {"__main__.py", "lsh_stack_config/cli.py"}
        if not required.issubset(app.namelist()) or app.testzip() is not None:
            raise ValueError("invalid zipapp")
    sys.stdout.write(f"Verified {name} from run {run['id']} ({artifact['digest']}).\n")
    return launcher


if __name__ == "__main__":
    try:
        data = verified_launcher(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"])
    except (
        OSError,
        ValueError,
        LookupError,
        TypeError,
        BadZipFile,
        subprocess.SubprocessError,
    ) as exc:
        sys.exit(f"Launcher reuse unavailable. {exc}")
    path = Path("dist") / LAUNCHER
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    path.chmod(0o755)
