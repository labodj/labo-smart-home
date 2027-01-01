"""Registry checks run without credentials, network access or real writes."""

import base64
import hashlib
import io
import json
import os
import tarfile
import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import registry


def pack(file, entries):
    with tarfile.open(file, "w:gz") as archive:
        for name, data in entries.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(TemporaryDirectory())))
        self.enterContext(patch("registry.time.sleep"))
        self.run = self.enterContext(patch("registry.subprocess.run"))
        self.meta = self.enterContext(patch("registry.metadata"))
        self.source = Mock()
        self.version = "1.0.0"
        self.package = {"name": "example", "version": self.version}
        self.npm = Path("example-1.0.0.tgz")
        self.pio = Path("example.tar.gz")
        self.manifest = json.dumps(self.package).encode()
        self.library = {"library.json": self.manifest, "src/main.cpp": b"content"}
        for path in ("package.json", "library.json"):
            Path(path).write_bytes(self.manifest)
        pack(self.npm, {"package/package.json": self.manifest})
        pack(self.pio, self.library)
        digest = base64.b64encode(hashlib.sha512(self.npm.read_bytes()).digest()).decode()
        self.info = dict(self.package, dist={"integrity": "sha512-" + digest})
        self.proof = {
            "attestations": [{"predicateType": registry.PROVENANCE, "bundle": {"proof": True}}]
        }
        self.pio_info = {
            "name": "example",
            "version": {"name": self.version},
            "owner": {"username": "owner"},
        }

    def test_validate_tested_manifest_and_exact_archive(self):
        for target, path in (("npm", self.npm), ("platformio", self.pio)):
            self.assertEqual(registry.package(target, Path("."), self.version), ("example", path))
            with self.assertRaises(ValueError):
                registry.package(target, Path("."), "0.9.9")
        pack(self.pio, {"library.json": b'{"name":"unrelated","version":"1.0.0"}'})
        with self.assertRaises(ValueError):
            registry.package("platformio", Path("."), self.version)
        Path("other.tgz").touch()
        with self.assertRaises(ValueError):
            registry.package("npm", Path("."), self.version)

    def test_npm_publish_once_then_verify_again(self):
        self.meta.side_effect = [None, None, self.info, None, self.proof, self.info, self.proof]
        for _ in range(2):
            registry.npm(self.source, "example", self.version, self.npm)
        self.run.assert_called_once()
        command = self.run.call_args.args[0]
        self.assertEqual(command[:3], ["npm", "publish", str(self.npm)])
        self.assertIn("--provenance", command)
        self.assertIn("--ignore-scripts", command)
        self.assertNotIn("GH_TOKEN", self.run.call_args.kwargs["env"])
        self.assertEqual(self.source.verify_build.call_count, 2)
        self.assertEqual(self.source.verify_build.call_args.kwargs["algorithm"], "sha512")

    def test_slow_npm_indexing_retries_only_the_reads(self):
        # Both endpoints can return 404 beyond the old 135-second window.
        delay = [None] * 12
        self.meta.side_effect = [None] + delay + [self.info] + delay + [self.proof]
        registry.npm(self.source, "example", self.version, self.npm)
        self.run.assert_called_once()
        self.source.verify_build.assert_called_once()

    def test_wrong_tarball_missing_proof_or_wrong_provenance(self):
        bad = dict(self.info, dist={"integrity": "wrong"})
        missing = [None] * registry.NPM_INDEX_ATTEMPTS
        self.meta.side_effect = [bad, self.info] + missing + [self.info, self.proof]
        self.source.verify_build.side_effect = ValueError("Invalid provenance")
        for reason in ("Different npm tarball", "timed out", "Invalid provenance"):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                registry.npm(self.source, "example", self.version, self.npm)
        self.run.assert_not_called()

    def test_platformio_publish_once_and_verify_fresh_install(self):
        self.meta.side_effect = [None, None, self.pio_info, self.pio_info]
        with (
            patch.dict(os.environ, PLATFORMIO_AUTH_TOKEN="fixture"),
            patch("registry.install", side_effect=[None, True, True]) as install,
        ):
            for _ in range(2):
                registry.platformio("owner", "example", self.version, self.pio)
        self.run.assert_called_once()
        self.assertEqual(self.run.call_args.args[0][:4], ["pio", "pkg", "publish", str(self.pio)])
        self.assertEqual(install.call_count, 3)

    def test_unknown_registry_status_is_never_permission_to_publish(self):
        self.meta.side_effect = HTTPError(
            "https://example.org", 503, "Unavailable", None, io.BytesIO()
        )
        with self.assertRaises(HTTPError):
            registry.npm(self.source, "example", self.version, self.npm)
        with self.assertRaises(HTTPError):
            registry.platformio("owner", "example", self.version, self.pio)
        self.run.assert_not_called()

    def test_missing_credentials_or_different_platformio_version(self):
        self.meta.side_effect = [None, dict(self.pio_info, version={"name": "1.0.1"})]
        with patch.dict(os.environ, PLATFORMIO_AUTH_TOKEN=""):
            for reason in ("Missing PlatformIO", "Unexpected PlatformIO"):
                with self.assertRaisesRegex(ValueError, reason):
                    registry.platformio("owner", "example", self.version, self.pio)
        self.run.assert_not_called()

    def test_public_install_uses_fresh_storage_without_token(self):
        self.run.return_value.returncode = 1
        with patch.dict(os.environ, PLATFORMIO_AUTH_TOKEN="fixture"):
            self.assertIsNone(registry.install("owner", "example", self.version, self.pio))
        env = self.run.call_args.kwargs["env"]
        self.assertNotIn("PLATFORMIO_AUTH_TOKEN", env)
        self.assertEqual(
            Path(env["PLATFORMIO_CORE_DIR"]).parent, Path(self.run.call_args.kwargs["cwd"])
        )
        self.assertIn("owner/example@1.0.0", self.run.call_args.args[0])

    def test_compare_platformio_contents_ignoring_only_installer_metadata(self):
        folder = Path("installed")
        (folder / "src").mkdir(parents=True)
        for path, data in self.library.items():
            (folder / path).write_bytes(data)
        (folder / ".piopm").touch()
        registry.compare_install(self.pio, folder)
        extra = folder / "src/.hidden"
        extra.touch()
        with self.assertRaisesRegex(ValueError, "Extra files"):
            registry.compare_install(self.pio, folder)
        extra.unlink()
        (folder / "src/main.cpp").write_text("different", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Different file"):
            registry.compare_install(self.pio, folder)
        (folder / "src/main.cpp").unlink()
        with self.assertRaisesRegex(ValueError, "missing file"):
            registry.compare_install(self.pio, folder)


class LookupTests(unittest.TestCase):
    @patch("registry.urlopen")
    def test_only_404_is_absent(self, read):
        for status in (401, 403, 429, 500):
            read.side_effect = HTTPError("https://example.org", status, "error", None, None)
            with self.subTest(status=status), self.assertRaises(HTTPError):
                registry.metadata("https://example.org")
        read.side_effect = HTTPError("https://example.org", 404, "missing", None, None)
        self.assertIsNone(registry.metadata("https://example.org"))
