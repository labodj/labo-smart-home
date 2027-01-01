"""Publish the tested archive once and read it back from the public registry."""

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import time
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import urlopen

from release import Release, require

NPM = "https://registry.npmjs.org"
PLATFORMIO = "https://api.registry.platformio.org/v3/packages"
PROVENANCE = "https://slsa.dev/provenance/v1"
# npm can acknowledge a publish several minutes before the public version
# and its provenance are indexed. Each lookup gets one immediate read and
# up to ten minutes of polling. The publish command stays outside the loop.
NPM_INDEX_ATTEMPTS = 41


def metadata(url):
    """Only a successful lookup reporting absence may allow a first publish."""
    try:
        with urlopen(url, timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        error.close()
        if error.code == 404:
            return None
        raise


def wait_for(read, attempts=10):
    """Wait for indexing without ever retrying a registry write."""
    for attempt in range(attempts):
        if attempt:
            time.sleep(15)
        result = read()
        if result is not None:
            return result
    raise ValueError("Registry indexing timed out. Re-run the failed job later.")


def package(registry, directory, version):
    npm = registry == "npm"
    manifest = Path("package.json" if npm else "library.json")
    source = json.loads(manifest.read_text(encoding="utf-8"))
    name = source["name"]
    require(re.fullmatch(r"[a-z0-9][a-z0-9.-]*", name), "Unexpected package name")
    require(source["version"] == version, "Package version differs from the tag")
    archives = list(directory.glob("*.tgz" if npm else "*.tar.gz"))
    require(len(archives) == 1, "Expected exactly one registry archive")
    archive = archives[0]
    with tarfile.open(archive, "r:gz") as tar:
        filename = "package/package.json" if npm else "library.json"
        entry = tar.getmember(filename)
        require(entry.isfile(), "Invalid package manifest")
        with tar.extractfile(entry) as stream:
            packed = json.load(stream)
    require((packed["name"], packed["version"]) == (name, version), "Wrong package in archive")
    return name, archive


def npm_proof(name, version):
    data = metadata(f"{NPM}/-/npm/v1/attestations/{name}@{version}")
    if data is not None:
        for record in data["attestations"]:
            if record["predicateType"] == PROVENANCE:
                return record["bundle"]
    return None


def npm(release, name, version, archive):
    url = f"{NPM}/{name}/{version}"
    published = metadata(url)
    if published is None:
        # Keep the caller's OIDC identity. No credentials or lifecycle scripts
        # from the package are needed to publish an existing tarball.
        env = os.environ.copy()
        env.pop("GH_TOKEN", None)
        tag = "next" if "-" in version else "latest"
        subprocess.run(
            [
                "npm",
                "publish",
                str(archive),
                "--registry",
                NPM,
                "--provenance",
                "--ignore-scripts",
                "--tag",
                tag,
            ],
            check=True,
            env=env,
            timeout=180,
        )
        published = wait_for(lambda: metadata(url), attempts=NPM_INDEX_ATTEMPTS)
    require(published["name"] == name and published["version"] == version, "Unexpected npm version")
    with archive.open("rb") as stream:
        integrity = base64.b64encode(hashlib.file_digest(stream, "sha512").digest()).decode()
    require(published["dist"]["integrity"] == "sha512-" + integrity, "Different npm tarball")
    # Verify the registry's own signature, even on a retry of an existing version.
    with TemporaryDirectory() as temp:
        bundle = Path(temp) / "provenance.json"
        proof = wait_for(lambda: npm_proof(name, version), attempts=NPM_INDEX_ATTEMPTS)
        bundle.write_text(json.dumps(proof), encoding="utf-8")
        release.verify_build(archive, str(bundle), algorithm="sha512")


def compare_install(archive, installed):
    """PlatformIO may recompress archives. Compare all payload paths and bytes."""
    require(installed.is_dir() and not installed.is_symlink(), "Missing PlatformIO installation")
    remaining = set()
    for path in installed.rglob("*"):
        require(not path.is_symlink(), "Unexpected link in installed library")
        if not path.is_dir() and path != installed / ".piopm":
            remaining.add(path.relative_to(installed).as_posix())
    with tarfile.open(archive, "r:gz") as tar:
        for entry in tar:
            if entry.isdir():
                continue
            name = PurePosixPath(entry.name).as_posix()
            require(entry.isfile() and name in remaining, f"Unexpected or missing file: {name}")
            remaining.remove(name)
            with tar.extractfile(entry) as stream, (installed / name).open("rb") as local:
                require(
                    hashlib.file_digest(stream, "sha256").digest()
                    == hashlib.file_digest(local, "sha256").digest(),
                    f"Different file: {name}",
                )
    require(not remaining, f"Extra files in published library: {sorted(remaining)}")


def install(owner, name, version, archive):
    # Never use the publisher's credentials or a cached installation as proof.
    with TemporaryDirectory() as temp:
        env = os.environ.copy()
        env.pop("PLATFORMIO_AUTH_TOKEN", None)
        env["PLATFORMIO_CORE_DIR"] = str(Path(temp) / "core")
        storage = Path(temp) / "install"
        storage.mkdir()
        result = subprocess.run(
            [
                "pio",
                "pkg",
                "install",
                "--global",
                "--skip-dependencies",
                "--storage-dir",
                str(storage),
                "--library",
                f"{owner}/{name}@{version}",
            ],
            env=env,
            timeout=120,
            cwd=temp,
            check=False,
        )
        if result.returncode:
            return None
        compare_install(archive, storage / name)
        return True


def platformio(owner, name, version, archive):
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", owner), "Invalid PlatformIO owner")
    url = f"{PLATFORMIO}/{owner}/library/{name}?version={version}"
    published = metadata(url)
    if published is None:
        require(os.environ.get("PLATFORMIO_AUTH_TOKEN"), "Missing PlatformIO publishing token")
        subprocess.run(
            [
                "pio",
                "pkg",
                "publish",
                str(archive),
                "--owner",
                owner,
                "--type",
                "library",
                "--no-interactive",
            ],
            check=True,
            timeout=180,
        )
        published = wait_for(lambda: metadata(url))
    require(
        published["owner"]["username"] == owner
        and published["name"] == name
        and published["version"]["name"] == version,
        "Unexpected PlatformIO package",
    )
    wait_for(lambda: install(owner, name, version, archive))


def main(command):
    release = Release.from_runner()
    version = release.tag[1:]
    registry = os.environ["RELEASE_REGISTRY"] if command == "check" else command
    require(registry in ("npm", "platformio"), "Invalid registry")
    name, archive = package(registry, Path(os.environ["RUNNER_TEMP"]) / "release-assets", version)
    if command == "check":
        return
    if registry == "npm":
        npm(release, name, version, archive)
    else:
        owner = os.environ.get("PLATFORMIO_PACKAGE_OWNER") or release.repo.split("/")[0]
        platformio(owner, name, version, archive)
    print(f"Verified {name}@{version} on {registry}")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except (ValueError, KeyError, OSError, tarfile.TarError, subprocess.SubprocessError) as error:
        sys.exit(f"Registry check failed: {error}")
