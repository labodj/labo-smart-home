"""Only a tested archive from a successful push of this exact revision is reusable."""

from __future__ import annotations

import hashlib
import io
import json
import runpy
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/reuse_launcher.py"


def _zip(name: str, data: bytes, *, app: bool = False) -> bytes:
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(name, data)
        if app:
            archive.writestr("lsh_stack_config/cli.py", b"pass")
    return buffer.getvalue()


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "fork",
        "branch",
        "event",
        "workflow",
        "failed",
        "sha",
        "docs",
        "expired",
        "wrong run",
        "foreign artifact",
        "tag artifact",
        "wrong commit",
        "incomplete zipapp",
        "digest",
        "wrong file",
    ],
)
def test_launcher_provenance(case: str) -> None:
    """Simulate the three GitHub responses before a release, entirely offline."""
    repo = "example/project"
    sha = "1" * 40
    run = {
        "id": 77,
        "head_sha": "2" * 40 if case == "sha" else sha,
        "head_repository": {"full_name": "example/fork" if case == "fork" else repo},
        "repository": {"full_name": repo, "id": 42},
        "head_branch": "dev" if case == "branch" else "main",
        "event": "pull_request" if case == "event" else "push",
        "path": ".github/workflows/test.yml" if case == "workflow" else ".github/workflows/ci.yml",
        "status": "completed",
        "conclusion": "failure" if case == "failed" else "success",
    }
    app = _zip("__main__.py", b"pass", app=case != "incomplete zipapp")
    archive = _zip("extra" if case == "wrong file" else "lsh-stack.pyz", app)
    artifact = {
        "id": 12,
        "name": f"launcher-{sha}",
        "expired": case == "expired",
        "workflow_run": {
            "id": 78 if case == "wrong run" else 77,
            "head_sha": "3" * 40 if case == "wrong commit" else sha,
            "head_branch": "v1.0.0" if case == "tag artifact" else "main",
            "repository_id": 42,
            "head_repository_id": 43 if case == "foreign artifact" else 42,
        },
        "digest": "sha256:" + hashlib.sha256(archive).hexdigest(),
    }
    responses = [
        json.dumps({"workflow_runs": [run]}).encode(),
        json.dumps({"artifacts": [] if case == "docs" else [artifact]}).encode(),
        archive + b"oops" if case == "digest" else archive,
    ]
    verify = runpy.run_path(str(SCRIPT))["verified_launcher"]
    with patch("subprocess.check_output", side_effect=responses) as get:
        if case == "valid":
            assert verify(repo, sha) == app
            assert get.call_args.args[0][-1] == "repos/example/project/actions/artifacts/12/zip"
        else:
            with pytest.raises(ValueError, match=r"workflow|archive|SHA-256|zipapp"):
                verify(repo, sha)
