"""Contract tests for tag identity, attestation checks and resumable releases."""

import hashlib
import json
import os
import subprocess
import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import release

SHA = "a" * 40
REPO = "example/library"
TAG = "v1.2.3"
WORKFLOW = f"{REPO}/.github/workflows/release.yml"
ENV = {
    "GITHUB_REPOSITORY": REPO,
    "GITHUB_SHA": SHA,
    "GITHUB_REF_NAME": TAG,
    "GITHUB_REF": f"refs/tags/{TAG}",
    "GITHUB_EVENT_NAME": "push",
    "GITHUB_WORKFLOW_REF": f"{WORKFLOW}@refs/tags/{TAG}",
    "GITHUB_WORKFLOW_SHA": SHA,
}
SOURCE = release.Release(REPO, SHA, TAG, WORKFLOW)


def asset(path):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"name": path.name, "state": "uploaded", "digest": "sha256:" + digest}


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.run_info = dict(
            id=10,
            repository={"id": 5},
            head_repository={"id": 5},
            head_branch="develop",
            head_sha=SHA,
            event="push",
            status="completed",
            conclusion="success",
            path=".github/workflows/ci.yml",
        )
        self.repo = dict(id=5, visibility="public", default_branch="develop")
        self.api = self.enterContext(patch.object(release.Release, "api", side_effect=self.lookup))

    def lookup(self, path):
        if path.startswith("commits/"):
            return {"sha": SHA, "commit": {"verification": {"verified": True}}}
        if path == "":
            return self.repo
        if path.startswith("compare/"):
            return {"merge_base_commit": {"sha": SHA}}
        if path.startswith("actions/workflows/ci.yml/runs?"):
            self.assertIn("branch=develop", path)
            self.assertIn(f"head_sha={SHA}", path)
            return {"workflow_runs": [self.run_info]}
        self.fail(f"Unexpected request: {path}")

    def test_only_the_calling_workflow_at_the_tag_can_publish(self):
        with patch.dict(os.environ, ENV):
            self.assertEqual(release.Release.from_runner(), SOURCE)
        for key, value in (
            ("GITHUB_REF", "refs/heads/main"),
            ("GITHUB_EVENT_NAME", "workflow_dispatch"),
            ("GITHUB_WORKFLOW_SHA", "b" * 40),
            ("GITHUB_WORKFLOW_REF", WORKFLOW + "@refs/heads/main"),
            ("GITHUB_REF_NAME", "v1/unsafe"),
        ):
            with (
                self.subTest(key=key),
                patch.dict(os.environ, ENV | {key: value}),
                self.assertRaises(ValueError),
            ):
                release.Release.from_runner()

    def test_public_branch_ci_and_same_repository_are_required(self):
        SOURCE.preflight("ci.yml", "")
        for key, value in (
            ("head_sha", "old"),
            ("event", "pull_request"),
            ("head_branch", "other"),
            ("head_repository", {"id": 6}),
            ("path", ".github/workflows/docs.yml"),
            ("status", "in_progress"),
            ("conclusion", "failure"),
        ):
            with (
                self.subTest(key=key),
                patch.dict(self.run_info, {key: value}),
                self.assertRaises(ValueError),
            ):
                SOURCE.preflight("ci.yml", "false")
        with patch.dict(self.repo, visibility="private"), self.assertRaises(ValueError):
            SOURCE.preflight("ci.yml", "false")
        with self.assertRaises(ValueError):
            SOURCE.preflight("ci.yml", "typo")

    def test_ref_and_ancestry_must_still_match(self):
        commit = {"sha": SHA}
        for replies in (
            [{"sha": "other"}],
            [commit, self.repo, {"merge_base_commit": {"sha": "other"}}],
            [commit, self.repo, {"merge_base_commit": {"sha": SHA}}, {"workflow_runs": []}],
        ):
            self.api.side_effect = replies
            with self.assertRaises(ValueError):
                SOURCE.preflight("ci.yml", "")

    def test_optional_signatures_cover_both_objects(self):
        commit = {"sha": SHA, "commit": {"verification": {"verified": True}}}
        ref = {"object": {"type": "tag", "sha": "b" * 40}}
        tag = {"object": {"sha": SHA}, "verification": {"verified": True}}
        self.api.side_effect = [commit, ref, tag]
        SOURCE.verify_tag(signed=True)
        for replies in (
            [{"sha": SHA, "commit": {"verification": {"verified": False}}}],
            [commit, {"object": {"type": "commit"}}],
            [commit, ref, dict(tag, verification={"verified": False})],
            [commit, ref, dict(tag, object={"sha": "other"})],
        ):
            self.api.side_effect = replies
            with self.assertRaises(ValueError):
                SOURCE.verify_tag(signed=True)


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(chdir(self.enterContext(TemporaryDirectory())))
        self.folder = Path("release-assets")
        self.folder.mkdir()
        self.a, self.b = self.folder / "one-1.2.3.zip", self.folder / "two.tgz"
        self.files = [self.a, self.b]
        for path in self.files:
            path.write_bytes(path.name.encode())
        self.draft = {
            "id": 7,
            "tag_name": TAG,
            "draft": True,
            "immutable": False,
            "assets": [],
            "html_url": "https://example.org/release",
        }
        self.gh = self.enterContext(patch.object(release, "gh", side_effect=self.github))
        self.exists = False

    def github(self, *args):
        if args[:2] == ("attestation", "verify"):
            for flag, value in (
                ("--repo", REPO),
                ("--source-ref", f"refs/tags/{TAG}"),
                ("--source-digest", SHA),
                ("--signer-digest", SHA),
                ("--signer-workflow", WORKFLOW),
            ):
                self.assertEqual(args[args.index(flag) + 1], value)
            self.assertIn("--deny-self-hosted-runners", args)
        elif args[0] == "api":
            endpoint = args[1].removeprefix(f"repos/{REPO}/")
            if endpoint.startswith("commits/"):
                return json.dumps({"sha": SHA})
            if endpoint.startswith("releases?"):
                self.assertIn("--paginate", args)
                return json.dumps([[], [self.draft] if self.exists else []])
            self.assertEqual(endpoint, "releases/7")
            if "PATCH" in args:
                self.assertEqual(args[-1], "draft=false")
                self.assertEqual(len(self.draft["assets"]), 2)
                self.draft.update(draft=False, immutable=True)
            return json.dumps(self.draft)
        elif args[:2] == ("release", "create"):
            self.assertFalse(self.exists)
            self.assertIn("--draft", args)
            self.assertIn("--verify-tag", args)
            self.assertIn("--generate-notes", args)
            self.exists = True
        elif args[:2] == ("release", "upload"):
            self.assertTrue(self.draft["draft"])
            self.assertNotIn("--clobber", args)
            for path in args[5:]:
                self.draft["assets"].append(asset(Path(path)))
        else:
            self.assertIn(args[:2], [("release", "verify"), ("release", "verify-asset")])
            self.assertTrue(self.draft["immutable"])
        return ""

    def test_exact_inventory_before_signing(self):
        names = "one-{version}.zip two.tgz"
        self.assertEqual(release.inventory(self.folder, names, "1.2.3"), self.files)
        for bad in ("", "two.tgz", names + " two.tgz", names + " missing"):
            with self.subTest(names=bad), self.assertRaises(ValueError):
                release.inventory(self.folder, bad, "1.2.3")
        self.a.write_bytes(b"")
        with self.assertRaises(ValueError):
            release.inventory(self.folder, names, "1.2.3")
        self.a.unlink()
        self.a.symlink_to(self.b.name)
        with self.assertRaises(ValueError):
            release.inventory(self.folder, names, "1.2.3")

    def test_new_release_and_read_only_retry(self):
        notes = Path(".github/releases/v1.2.3.md")
        notes.parent.mkdir(parents=True)
        notes.write_text("Upgrade instructions", encoding="utf-8")
        for _ in range(2):
            release_id = SOURCE.stage(self.files, "proof.json")
            SOURCE.publish(self.files, release_id)
        calls = [c.args for c in self.gh.call_args_list]
        create = next(c for c in calls if c[:2] == ("release", "create"))
        body = create[create.index("--notes") + 1]
        self.assertTrue(body.startswith("Upgrade instructions"))
        self.assertIn(f"commit={SHA}", body)
        self.assertIn(f"file={self.a.name}", body)
        self.assertIn(f"--source-ref refs/tags/{TAG}", body)
        self.assertIn('--signer-workflow "$repo/.github/workflows/release.yml"', body)
        self.assertEqual(sum("PATCH" in c for c in calls), 1)
        self.assertEqual(sum("upload" in c for c in calls), 1)
        self.assertEqual(sum("verify-asset" in c for c in calls), 4)
        self.assertEqual(sum("--bundle" in c for c in calls), 4)

    @patch("release.time.sleep")
    def test_delayed_visibility_never_repeats_a_write(self, sleep):
        pending = {"draft", "files", "published"}

        def delayed(*args):
            response = self.github(*args)
            if args[0] != "api" or "PATCH" in args:
                return response
            if "releases?" in args[1] and self.exists and "draft" in pending:
                pending.remove("draft")
                return "[[]]"
            if args[1].endswith("/releases/7"):
                if "files" in pending:
                    pending.remove("files")
                    return json.dumps(dict(self.draft, assets=[]))
                if not self.draft["draft"] and "published" in pending:
                    pending.remove("published")
                    return json.dumps(dict(self.draft, draft=True, immutable=False))
            return response

        self.gh.side_effect = delayed
        SOURCE.publish(self.files, SOURCE.stage(self.files, "proof"))
        self.assertFalse(pending)
        self.assertEqual(sleep.call_count, 3)
        for operation in ("create", "upload", "PATCH"):
            self.assertEqual(sum(operation in c.args for c in self.gh.call_args_list), 1)

    @patch("release.time.sleep")
    def test_missing_draft_times_out_without_creating_another(self, sleep):
        with patch.object(release.Release, "find", return_value=None):
            with self.assertRaises(release.PendingRelease):
                SOURCE.stage(self.files, "proof")
        self.assertEqual(sleep.call_count, 5)
        self.assertEqual(sum("create" in c.args for c in self.gh.call_args_list), 1)
        self.assertFalse(any("upload" in c.args for c in self.gh.call_args_list))

    @patch("release.time.sleep")
    def test_unexpected_content_is_not_treated_as_indexing_delay(self, sleep):
        self.draft["assets"] = [dict(asset(self.a), digest="different")]
        with self.assertRaisesRegex(ValueError, "Different asset"):
            SOURCE.check_release(7, self.files)
        sleep.assert_not_called()

    def test_published_retry_only_verifies(self):
        self.exists = True
        self.draft.update(draft=False, immutable=True, assets=list(map(asset, self.files)))
        Path("CITATION.cff").write_text('version: "1.2.3"\n', encoding="utf-8")
        runtime = dict(
            RUNNER_TEMP=".",
            RELEASE_FILES="one-{version}.zip two.tgz",
            RELEASE_REGISTRY="github",
            BRANCH_WORKFLOW="ci.yml",
            REQUIRE_SIGNATURES="",
            GITHUB_OUTPUT="outputs",
        )
        with (
            patch.dict(os.environ, ENV | runtime),
            patch("release.subprocess.check_output", return_value=SHA),
            patch.object(release.Release, "preflight"),
        ):
            release.main("check")
        self.assertEqual(Path("outputs").read_text().strip(), "published=true")
        calls = [c.args for c in self.gh.call_args_list]
        self.assertEqual(sum("attestation" in c for c in calls), 2)
        self.assertEqual(sum("verify-asset" in c for c in calls), 2)
        self.assertFalse(
            any({"create", "upload", "PATCH", "--bundle"}.intersection(c) for c in calls)
        )

    def test_retry_uploads_only_missing_files(self):
        self.exists = True
        self.draft["assets"] = [asset(self.a)]
        self.assertEqual(SOURCE.stage(self.files, "bundle"), 7)
        self.assertEqual(self.draft["assets"], list(map(asset, self.files)))

    def test_refuse_mutation_of_existing_files(self):
        for bad in (
            dict(asset(self.a), digest="wrong"),
            dict(asset(self.a), state="starter"),
            dict(asset(self.a), name="extra.zip"),
            asset(self.b),
        ):
            self.draft["assets"] = [bad, asset(self.b)]
            with self.assertRaises(ValueError):
                release.validate_assets(self.draft, self.files, partial=True)
        self.draft.update(draft=False, assets=list(map(asset, self.files)))
        with self.assertRaises(ValueError):
            release.validate_assets(self.draft, self.files)
        self.draft.update(immutable=True, assets=[asset(self.a)])
        with self.assertRaises(ValueError):
            release.validate_assets(self.draft, self.files, partial=True)

    def test_fail_closed_on_attestation_or_api_error(self):
        with self.assertRaises(ValueError):
            SOURCE.stage(self.files, "")
        self.gh.side_effect = subprocess.CalledProcessError(1, "gh")
        with self.assertRaises(subprocess.CalledProcessError):
            SOURCE.stage(self.files, "bundle")
        with self.assertRaises(subprocess.CalledProcessError):
            SOURCE.find()
        self.assertFalse(self.exists)
