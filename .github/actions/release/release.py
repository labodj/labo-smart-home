"""Publish only the named, attested files of an already tested public commit.

The calling workflow checks out the tag at the workspace root. The composite
action itself may come from a different repository pinned to an immutable SHA.
All API calls and the signing identity must refer to the caller.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from urllib.parse import quote, urlencode


def require(condition, message):
    if not condition:
        raise ValueError(message)


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True, timeout=90)


class PendingRelease(ValueError):
    """GitHub acknowledged a write, but its read API still reports an older state."""


def retry(command, attempts=6):
    """Retry reads only. Invalid identities, assets and digests fail immediately."""
    for attempt in range(attempts):
        try:
            return command()
        except (PendingRelease, subprocess.CalledProcessError):
            if attempt == attempts - 1:
                raise
            time.sleep(5 * (attempt + 1))


def inventory(directory, filenames, version):
    """Reject missing, extra, empty, nested or linked files before signing."""
    names = filenames.replace("{version}", version).split()
    require(names and len(names) == len(set(names)), "Expected a unique list of release files")
    require(not directory.is_symlink() and directory.is_dir(), "Invalid release directory")
    require({p.name for p in directory.iterdir()} == set(names), "Unexpected release inventory")
    for name in names:
        path = directory / name
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", name), f"Invalid filename: {name}")
        require(
            not path.is_symlink() and path.is_file() and path.stat().st_size,
            f"Invalid file: {name}",
        )
    return sorted(directory / name for name in names)


def validate_assets(release, files, *, partial=False):
    """Only a draft can be resumed. Never replace a file or ignore an extra one."""
    expected = {p.name: p for p in files}
    existing = set()
    for asset in release["assets"]:
        name = asset["name"]
        require(name in expected and name not in existing, f"Unexpected or duplicate asset: {name}")
        require(asset["state"] == "uploaded", f"Incomplete upload: {name}")
        with expected[name].open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        require(asset["digest"] == "sha256:" + digest, f"Different asset already exists: {name}")
        existing.add(name)
    missing = [expected[name] for name in sorted(expected.keys() - existing)]
    require(not missing or (partial and release["draft"]), f"Missing release assets: {missing}")
    require(release["draft"] or release["immutable"] is True, "Existing release is mutable")
    return missing


@dataclass(frozen=True)
class Release:
    repo: str
    sha: str
    tag: str
    workflow: str

    @classmethod
    def from_runner(cls):
        env = os.environ
        repo, sha, tag = env["GITHUB_REPOSITORY"], env["GITHUB_SHA"], env["GITHUB_REF_NAME"]
        require(
            env["GITHUB_EVENT_NAME"] == "push" and env["GITHUB_REF"] == f"refs/tags/{tag}",
            "Only a tag push can publish",
        )
        require(
            re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?", tag), "Invalid release tag"
        )
        workflow, ref = env["GITHUB_WORKFLOW_REF"].split("@", 1)
        require(
            workflow.startswith(repo + "/.github/workflows/") and ref == env["GITHUB_REF"],
            "Expected a workflow in this repository at the release tag",
        )
        require(env["GITHUB_WORKFLOW_SHA"] == sha, "Workflow differs from the tagged revision")
        return cls(repo, sha, tag, workflow)

    def api(self, endpoint, *args):
        return json.loads(gh("api", f"repos/{self.repo}/{endpoint}".rstrip("/"), *args))

    def verify_tag(self, signed=False):
        # The commits endpoint dereferences both lightweight and annotated tags.
        commit = self.api(f"commits/refs/tags/{self.tag}")
        require(commit["sha"] == self.sha, "Remote tag no longer points at this commit")
        if signed:
            require(commit["commit"]["verification"]["verified"], "Unverified source commit")
            obj = self.api(f"git/ref/tags/{self.tag}")["object"]
            require(obj["type"] == "tag", "Expected an annotated signed tag")
            tag = self.api("git/tags/" + obj["sha"])
            require(
                tag["verification"]["verified"] and tag["object"]["sha"] == self.sha,
                "Unverified tag or unexpected target",
            )

    def preflight(self, branch_workflow, signatures):
        require(signatures in ("", "false", "true"), "Set REQUIRE_SIGNATURES to true or false")
        self.verify_tag(signed=signatures == "true")
        repo = self.api("")
        require(repo["visibility"] == "public", "Expected public release sources")
        branch = repo["default_branch"]
        comparison = self.api(f"compare/{self.sha}...{quote(branch, safe='')}?per_page=1")
        require(comparison["merge_base_commit"]["sha"] == self.sha, "Commit outside default branch")
        filename = branch_workflow or self.workflow.rsplit("/", 1)[1]
        params = urlencode({"branch": branch, "event": "push", "head_sha": self.sha, "per_page": 1})
        runs = self.api(f"actions/workflows/{filename}/runs?{params}")["workflow_runs"]
        require(runs, f"No push CI for {self.sha} on {branch}")
        run = runs[0]
        require(
            run["repository"]["id"] == run["head_repository"]["id"] == repo["id"]
            and run["path"] == f".github/workflows/{filename}"
            and run["event"] == "push"
            and run["head_branch"] == branch
            and run["head_sha"] == self.sha
            and run["status"] == "completed"
            and run["conclusion"] == "success",
            f"Expected a successful push on {branch} for this exact commit",
        )
        print(f"Verified {self.sha} against {branch} run {run['id']}")

    def verify_build(self, path, bundle=None, *, algorithm="sha256"):
        args = [
            "attestation",
            "verify",
            str(path),
            "--repo",
            self.repo,
            "--signer-workflow",
            self.workflow,
            "--source-ref",
            "refs/tags/" + self.tag,
            "--source-digest",
            self.sha,
            "--signer-digest",
            self.sha,
            "--deny-self-hosted-runners",
            "--digest-alg",
            algorithm,
        ]
        if bundle:
            args.extend(["--bundle", bundle])
        gh(*args)

    def find(self):
        # GET releases/tags only lists published releases. Include private drafts
        # and distinguish a genuine first run from an API or permission failure.
        pages = self.api("releases?per_page=100", "--paginate", "--slurp")
        matches = [r for page in pages for r in page if r["tag_name"] == self.tag]
        require(len(matches) <= 1, "Multiple releases for this tag")
        return matches[0] if matches else None

    def created_draft(self):
        release = self.find()
        if release is None:
            raise PendingRelease("New draft is not yet visible in the releases list")
        require(release["draft"], "Expected the new release to be a draft")
        return release

    def release_notes(self, files):
        """Include a copyable check for the exact build, even without curated notes."""
        notes = Path(".github/releases") / (self.tag + ".md")
        body = notes.read_text(encoding="utf-8").strip() if notes.is_file() else ""
        url = f"https://github.com/{self.repo}"
        workflow = self.workflow.removeprefix(self.repo + "/")
        return f"""{body}

### Verify the download

[Source commit]({url}/commit/{self.sha}) · [Release workflow]({url}/blob/{self.sha}/{workflow})

Run these commands with GitHub CLI in the download folder. For another attached file,
change `file` to its name. The automatic source archives are outside this check.

```sh
repo={self.repo}
file={files[0].name}
commit={self.sha}
gh release verify {self.tag} -R "$repo" && \\
gh release verify-asset {self.tag} "$file" -R "$repo" && \\
gh attestation verify "$file" -R "$repo" --deny-self-hosted-runners \\
  --signer-workflow "$repo/{workflow}" --signer-digest "$commit" \\
  --source-ref refs/tags/{self.tag} --source-digest "$commit"
```
""".lstrip()

    def stage(self, files, bundle):
        require(bundle, "Missing attestation bundle")
        for path in files:
            self.verify_build(path, bundle)
            retry(partial(self.verify_build, path))
        self.verify_tag()
        release = self.find()
        if release is None:
            title = self.repo.split("/")[1] + " " + self.tag
            args = [
                "release",
                "create",
                self.tag,
                "--repo",
                self.repo,
                "--draft",
                "--verify-tag",
                "--target",
                self.sha,
                "--title",
                title,
                "--notes",
                self.release_notes(files),
                "--generate-notes",
            ]
            if "-" in self.tag:
                args.append("--prerelease")
            gh(*args)
            # The first list request after creation can still omit the new draft.
            # Wait for the same lookup used by the uploader. Never repeat creation.
            release = retry(self.created_draft)
        missing = validate_assets(release, files, partial=True)
        if missing:
            gh("release", "upload", self.tag, "--repo", self.repo, *map(str, missing))
        self.check_release(release["id"], files)
        return release["id"]

    def check_release(self, release_id, files, *, published=False):
        def read():
            release = self.api(f"releases/{release_id}")
            require(release["tag_name"] == self.tag, "Release tag changed")
            if validate_assets(release, files, partial=True):
                raise PendingRelease("Uploaded files are not yet visible on the draft")
            if published and release["draft"]:
                raise PendingRelease("Publication is not yet visible")
            return release

        return retry(read)

    def publish(self, files, release_id):
        self.verify_tag()
        release = self.check_release(release_id, files)
        if release["draft"]:
            self.api(f"releases/{release_id}", "--method", "PATCH", "-F", "draft=false")
        self.verify_published(self.check_release(release_id, files, published=True), files)

    def verify_published(self, release, files):
        require(not release["draft"], "Release is still a draft")
        retry(lambda: gh("release", "verify", self.tag, "--repo", self.repo))
        for path in files:
            retry(partial(gh, "release", "verify-asset", self.tag, str(path), "--repo", self.repo))
        print(f"Verified immutable release {release['html_url']} ({len(files)} assets)")


def main(command):
    release = Release.from_runner()
    files = inventory(
        Path(os.environ["RUNNER_TEMP"]) / "release-assets",
        os.environ["RELEASE_FILES"],
        release.tag[1:],
    )
    if command == "check":
        require(
            os.environ["RELEASE_REGISTRY"] in ("github", "npm", "platformio"), "Unknown registry"
        )
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        require(head == release.sha, "Unexpected checkout")
        citation = Path("CITATION.cff").read_text(encoding="utf-8").splitlines()
        require(f'version: "{release.tag[1:]}"' in citation, "Tag differs from CITATION.cff")
        release.preflight(os.environ["BRANCH_WORKFLOW"], os.environ["REQUIRE_SIGNATURES"].lower())
        existing = release.find()
        if existing:
            validate_assets(existing, files, partial=True)
            if not existing["draft"]:
                # A completed release must already have provenance. A retry
                # cannot sign it retroactively or republish a registry version.
                for path in files:
                    release.verify_build(path)
                release.verify_published(existing, files)
                with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
                    print("published=true", file=out)
    elif command == "stage":
        release_id = release.stage(files, os.environ["BUNDLE"])
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            print(f"release-id={release_id}", file=out)
    elif command == "publish":
        release.publish(files, int(os.environ["RELEASE_ID"]))
    else:
        raise ValueError("Invalid release step")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"Release stopped: {error}")
