import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import publish_validated_sync as sync


def check(name, conclusion="success", sha="a" * 40, app=15368, id=1):
    return {
        "name": name,
        "conclusion": conclusion,
        "status": "completed" if conclusion else "in_progress",
        "head_sha": sha,
        "app": {"id": app},
        "id": id,
    }


class Checks(unittest.TestCase):
    def setUp(self):
        self.sha = "a" * 40
        self.checks = [check(n) for n in sync.REQUIRED]

    def assess(self, checks):
        return sync.check_state([{"check_runs": checks}], self.sha)

    def test_required_audit_success(self):
        self.assertEqual(self.assess(self.checks), ([], []))

    def test_missing_wrong_sha_wrong_app_and_running(self):
        name = sync.REQUIRED[0]
        for checks in (
            [],
            [check(name, sha="b" * 40)],
            [check(name, app=123)],
            [check(name, conclusion=None)],
        ):
            with self.subTest(checks=checks):
                self.assertEqual(self.assess(checks), ([name], []))

    def test_neutral_skipped_and_failure_are_not_success(self):
        name = sync.REQUIRED[0]
        for conclusion in ("failure", "skipped", "neutral", "cancelled"):
            with self.subTest(conclusion=conclusion):
                self.assertEqual(self.assess([check(name, conclusion)]), ([], [name]))

    def test_newest_check_wins(self):
        self.assertEqual(
            self.assess(self.checks + [check(sync.REQUIRED[0], "failure", id=2)]),
            ([], [sync.REQUIRED[0]]),
        )


class Candidate(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.oldcwd = os.getcwd()
        self.addCleanup(os.chdir, self.oldcwd)
        os.chdir(self.temp.name)
        self.git("init", "-q", "-b", "fork")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        Path("base").write_text("base")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.root = self.git("rev-parse", "HEAD")
        self.git("switch", "-qc", "upstream")
        Path("upstream").write_text("upstream")
        self.git("add", ".")
        self.git("commit", "-qm", "upstream")
        self.source = self.git("rev-parse", "HEAD")
        self.git("switch", "-q", "fork")
        Path("fork").write_text("fork")
        self.git("add", ".")
        self.git("commit", "-qm", "fork")
        self.base = self.git("rev-parse", "HEAD")
        self.git("merge", "--no-ff", "-qm", "merge upstream", "upstream")
        self.candidate = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.check_output(["git", *args], text=True).strip()

    def test_equivalent_candidate_accepts_different_commit_timestamp(self):
        tree = self.git("rev-parse", "HEAD^{tree}")
        other = self.git("commit-tree", tree, "-p", self.base, "-p", self.source, "-m", "other")
        self.assertNotEqual(other, self.candidate)
        sync.verify_candidate(other, self.base, self.source, tree)

    def test_wrong_parent_or_tree_rejected(self):
        tree = self.git("rev-parse", "HEAD^{tree}")
        with self.assertRaises(RuntimeError):
            sync.verify_candidate(self.source, self.base, self.source, tree)
        with self.assertRaises(RuntimeError):
            sync.verify_candidate(
                self.candidate,
                self.base,
                self.source,
                self.git("rev-parse", "fork~1^{tree}"),
            )

    def test_publish_requires_current_base(self):
        with patch.object(sync, "remote_tip", return_value="b" * 40), patch.object(sync, "git") as git:
            with self.assertRaises(RuntimeError):
                sync.publish(self.candidate, self.base, "refs/heads/fork")
            git.assert_not_called()

    def test_stage_failure_and_retry_publish_identical_validated_commit(self):
        self.git("init", "--bare", "-q", "remote.git")
        self.git("remote", "add", "origin", str(Path("remote.git").resolve()))
        self.git("push", "-q", "origin", self.base + ":refs/heads/fork")
        ref = f"refs/heads/sync/validated/{self.base}-{self.source}"
        env = {"GH_REPO": "example/test", "FORK_BRANCH": "fork", "GH_TOKEN": "dummy", "SYNC_TOKEN": "stage-token"}
        with patch.dict(os.environ, env), patch.object(sync, "wait_for_runs", side_effect=RuntimeError("red")):
            with self.assertRaisesRegex(RuntimeError, "red"):
                sync.main(self.base, self.source)
        self.assertEqual(sync.remote_tip("refs/heads/fork"), self.base)
        self.assertEqual(sync.remote_tip(ref), self.candidate)
        tree = self.git("rev-parse", "HEAD^{tree}")
        other = self.git("commit-tree", tree, "-p", self.base, "-p", self.source, "-m", "retry")
        self.git("reset", "--hard", other)
        with (
            patch.dict(os.environ, env),
            patch.object(sync, "wait_for_runs") as gate,
            patch.object(sync, "wait_for_checks"),
        ):
            sync.main(self.base, self.source)
            gate.assert_called_once_with(
                "example/test",
                ref.removeprefix("refs/heads/"),
                self.candidate,
            )
        self.assertEqual(sync.remote_tip("refs/heads/fork"), self.candidate)
        self.assertIsNone(sync.remote_tip(ref))

    def test_publish_pushes_exact_candidate_without_force(self):
        with patch.object(sync, "remote_tip", return_value=self.base), patch.object(sync, "git") as git:
            sync.publish(self.candidate, self.base, "refs/heads/fork")
            git.assert_called_once_with(*sync.PUSH_ARGS, f"{self.candidate}:refs/heads/fork")


class MergePaths(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        os.chdir(temp.name)
        sync.git("init", "-q", "-b", "fork")
        sync.git("config", "user.name", "Test")
        sync.git("config", "user.email", "test@example.com")
        Path(".github/workflows").mkdir(parents=True)
        Path(".github/workflows/ci.yml").write_text("original")
        Path("source").write_text("base")
        sync.git("add", ".")
        sync.git("commit", "-qm", "root")
        sync.git("switch", "-qc", "upstream")
        Path(".github/workflows/ci.yml").write_text("upstream")
        Path(".github/workflows/new.yml").write_text("upstream-only")
        Path("new-source").write_text("upstream addition")
        sync.git("add", ".")
        sync.git("commit", "-qm", "upstream")
        self.source = sync.git("rev-parse", "HEAD")
        sync.git("switch", "-q", "fork")
        Path(".github/workflows/ci.yml").write_text("fork")
        sync.git("add", ".")
        sync.git("commit", "-qm", "fork")
        self.base = sync.git("rev-parse", "HEAD")

    def test_workflow_conflict_keeps_fork_and_merges_source(self):
        self.assertTrue(sync.prepare_merge(self.base, self.source))
        self.assertEqual(Path(".github/workflows/ci.yml").read_text(), "fork")
        self.assertFalse(Path(".github/workflows/new.yml").exists())
        self.assertEqual(Path("new-source").read_text(), "upstream addition")
        self.assertEqual(
            sync.git("rev-list", "--parents", "-n", "1", "HEAD").split()[1:],
            [self.base, self.source],
        )

    def test_workflow_only_merge_records_ancestry_even_when_tree_is_unchanged(self):
        sync.git("switch", "-q", "upstream")
        sync.git("rm", "new-source")
        sync.git("commit", "-qm", "workflow-only final tree")
        source = sync.git("rev-parse", "HEAD")
        sync.git("switch", "-q", "fork")
        self.assertTrue(sync.prepare_merge(self.base, source))
        self.assertEqual(sync.git("rev-parse", "HEAD^{tree}"), sync.git("rev-parse", f"{self.base}^{{tree}}"))
        self.assertEqual(sync.git("rev-list", "--parents", "-n", "1", "HEAD").split()[1:], [self.base, source])

    def test_real_source_conflict_aborts_without_changing_fork(self):
        sync.git("switch", "-q", "upstream")
        Path("source").write_text("upstream")
        sync.git("commit", "-qam", "upstream source")
        source = sync.git("rev-parse", "HEAD")
        sync.git("switch", "-q", "fork")
        Path("source").write_text("fork")
        sync.git("commit", "-qam", "fork source")
        base = sync.git("rev-parse", "HEAD")
        self.assertFalse(sync.prepare_merge(base, source))
        self.assertEqual(sync.git("rev-parse", "HEAD"), base)
        self.assertEqual(sync.git("status", "--porcelain"), "")


class ValidationRuns(unittest.TestCase):
    def test_only_push_event_checks_are_eligible(self):
        common = {"head_sha": "sha", "head_branch": "stage", "status": "completed", "conclusion": "success"}
        push = dict(common, id=1, event="push")
        dispatch = dict(common, id=2, event="workflow_dispatch")
        other_sha = dict(common, id=3, event="push", head_sha="wrong")
        with patch.object(
            sync.subprocess, "check_output", return_value=json.dumps({"workflow_runs": [push, dispatch, other_sha]})
        ) as api:
            self.assertEqual(sync.latest_run("example/test", "security.yml", "stage", "sha"), push)
            self.assertIn("event=push", api.call_args.args[0])

    def test_missing_sync_token_stops_before_staging(self):
        with (
            patch.dict(os.environ, {"GH_REPO": "example/test", "FORK_BRANCH": "fork", "SYNC_TOKEN": ""}),
            patch.object(sync, "remote_tip") as remote,
        ):
            with self.assertRaisesRegex(RuntimeError, "SYNC_TOKEN"):
                sync.main("base", "source")
            remote.assert_not_called()

    def test_failed_workflow_blocks_publication(self):
        with (
            patch.object(sync, "VALIDATION_WORKFLOWS", ("security.yml",)),
            patch.object(
                sync,
                "latest_run",
                return_value={"status": "completed", "conclusion": "failure"},
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "security.yml"):
                sync.wait_for_runs("example/test", "stage", "sha", timeout=1, interval=0)


if __name__ == "__main__":
    unittest.main()
