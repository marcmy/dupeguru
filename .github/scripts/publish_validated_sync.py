#!/usr/bin/env python3
"""Validate a clean upstream merge on an isolated ref before publishing its exact SHA."""

import json
import os
import subprocess
import sys
import time

REQUIRED = ("Audit GitHub Actions",)
VALIDATION_WORKFLOWS = (
    "security.yml",
    "default.yml",
    "build-artifacts.yml",
    "codeql.yml",
)
PROTECTED_PATHS = (
    ".github/workflows",
    ".github/actions",
    ".github/scripts",
    ".github/dependabot.yml",
)
PUSH_ARGS = (
    "-c",
    "http.https://github.com/.extraheader=",
    "-c",
    "credential.helper=",
    "-c",
    "credential.helper=!gh auth git-credential",
    "push",
    "origin",
)


def git(*args, env=None):
    return subprocess.check_output(["git", *args], text=True, env=env).strip()


def log(message):
    print(message, file=sys.stderr, flush=True)


def remote_tip(ref):
    result = git("ls-remote", "--heads", "origin", ref)
    return result.split()[0] if result else None


def prepare_merge(base, source):
    """Keep fork automation byte-for-byte; leave genuine source conflicts for a PR."""
    subprocess.run(
        ["git", "merge", "--no-edit", "--no-commit", "--no-ff", source],
        stdout=sys.stderr,
        stderr=sys.stderr,
        check=False,
    )
    if git("rev-parse", "--verify", "MERGE_HEAD") != source:
        raise RuntimeError("Merge did not enter the expected state.")
    for path in PROTECTED_PATHS:
        git("rm", "-r", "-q", "-f", "--ignore-unmatch", "--", path)
        if (
            subprocess.run(
                ["git", "cat-file", "-e", f"{base}:{path}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ).returncode
            == 0
        ):
            git("checkout", base, "--", path)
    if git("diff", "--name-only", "--diff-filter=U"):
        log("Source conflicts remain; opening or refreshing the conflict PR.")
        git("merge", "--abort")
        return False
    git("diff", "--cached", "--exit-code", base, "--", *PROTECTED_PATHS)
    git("commit", "--no-edit")
    return True


def latest_run(repo, workflow, branch, sha):
    data = json.loads(
        subprocess.check_output(
            [
                "gh",
                "api",
                "--method",
                "GET",
                f"repos/{repo}/actions/workflows/{workflow}/runs",
                "-f",
                "event=workflow_dispatch",
                "-f",
                f"branch={branch}",
                "-f",
                f"head_sha={sha}",
                "-f",
                "per_page=100",
            ],
            text=True,
        )
    )
    matches = [
        run
        for run in data["workflow_runs"]
        if run["head_sha"] == sha and run["head_branch"] == branch and run["event"] == "workflow_dispatch"
    ]
    return max(matches, key=lambda run: run["id"], default=None)


def dispatch(repo, workflow, branch, base):
    args = ["gh", "workflow", "run", workflow, "--repo", repo, "--ref", branch]
    if workflow == "security.yml":
        args.extend(["-f", f"sync_base={base}"])
    subprocess.run(args, stdout=sys.stderr, check=True)


def wait_for_runs(repo, branch, sha, timeout=30 * 60, interval=30):
    deadline = time.monotonic() + timeout
    while True:
        pending = []
        for workflow in VALIDATION_WORKFLOWS:
            run = latest_run(repo, workflow, branch, sha)
            if not run or run["status"] != "completed":
                pending.append(workflow)
            elif run["conclusion"] != "success":
                raise RuntimeError(f"{workflow} validation did not pass.")
        if not pending:
            log("All four validation workflows passed on " + sha)
            return
        if time.monotonic() >= deadline:
            raise RuntimeError("Timed out waiting for " + ", ".join(pending))
        log("Waiting for " + ", ".join(pending))
        time.sleep(interval)


def ensure_validation_runs(repo, branch, sha, base):
    # GITHUB_TOKEN pushes do not trigger push workflows. Explicit dispatch does.
    for workflow in VALIDATION_WORKFLOWS:
        if latest_run(repo, workflow, branch, sha) is None:
            dispatch(repo, workflow, branch, base)
    wait_for_runs(repo, branch, sha)


def verify_candidate(candidate, base, source, tree):
    if git("rev-list", "--parents", "-n", "1", candidate).split() != [
        candidate,
        base,
        source,
    ]:
        raise RuntimeError("Validation candidate does not have the expected merge parents.")
    if git("rev-parse", f"{candidate}^{{tree}}") != tree:
        raise RuntimeError("Validation candidate differs from the freshly merged tree.")


def check_state(pages, sha):
    latest = {}
    for page in pages:
        for check in page["check_runs"]:
            name = check["name"]
            if name in REQUIRED and check["head_sha"] == sha and (check.get("app") or {}).get("id") == 15368:
                if name not in latest or check["id"] > latest[name]["id"]:
                    latest[name] = check
    pending, failed = [], []
    for name in REQUIRED:
        result = latest.get(name)
        if not result or result["status"] != "completed":
            pending.append(name)
        elif result["conclusion"] != "success":
            failed.append(name)
    return pending, failed


def wait_for_checks(repo, candidate, timeout=15 * 60, interval=30):
    deadline = time.monotonic() + timeout
    while True:
        raw = subprocess.check_output(
            [
                "gh",
                "api",
                "--paginate",
                "--jq",
                ".check_runs[]",
                f"repos/{repo}/commits/{candidate}/check-runs?filter=latest&per_page=100",
            ],
            text=True,
        )
        pending, failed = check_state(
            [{"check_runs": [json.loads(line) for line in raw.splitlines() if line.strip()]}],
            candidate,
        )
        if failed:
            raise RuntimeError("Validation checks did not pass: " + ", ".join(failed))
        if not pending:
            log("Required audit succeeded on " + candidate)
            return
        if time.monotonic() >= deadline:
            raise RuntimeError("Timed out waiting for required checks: " + ", ".join(pending))
        log("Waiting for " + ", ".join(pending))
        time.sleep(interval)


def publish(candidate, base, ref):
    if remote_tip(ref) != base:
        raise RuntimeError("The protected branch advanced during validation. Retry from its new tip.")
    # No force: Git independently rejects a concurrent non-fast-forward update.
    git(*PUSH_ARGS, f"{candidate}:{ref}")


def main(base, source):
    repo = os.environ["GH_REPO"]
    fork_ref = "refs/heads/" + os.environ["FORK_BRANCH"]
    candidate = git("rev-parse", "HEAD")
    tree = git("rev-parse", "HEAD^{tree}")
    verify_candidate(candidate, base, source, tree)
    ref = f"refs/heads/sync/validated/{base}-{source}"
    existing = remote_tip(ref)
    if existing:
        git("fetch", "--no-tags", "origin", ref)
        candidate = git("rev-parse", "FETCH_HEAD")
        if candidate != existing:
            raise RuntimeError("Validation ref changed during fetch.")
        verify_candidate(candidate, base, source, tree)
        log("Resuming existing validation candidate " + candidate)
    else:
        git(*PUSH_ARGS, f"{candidate}:{ref}")
        if remote_tip(ref) != candidate:
            raise RuntimeError("Validation ref does not contain the expected commit.")
        log("Staged " + candidate + " for required checks.")
    ensure_validation_runs(repo, ref.removeprefix("refs/heads/"), candidate, base)
    wait_for_checks(repo, candidate)
    publish(candidate, base, fork_ref)
    git("reset", "--hard", candidate)
    try:
        # Delete only our exact ref; failure leaves a harmless diagnostic branch.
        git(*PUSH_ARGS, f"--force-with-lease={ref}:{candidate}", f":{ref}")
    except subprocess.CalledProcessError:
        log("::warning::Validated merge published; temporary ref cleanup failed.")
    print(candidate)


def sync(base, source):
    if prepare_merge(base, source):
        main(base, source)
    else:
        print("conflict")


if __name__ == "__main__":
    try:
        sync(*sys.argv[1:])
    except (RuntimeError, subprocess.CalledProcessError) as error:
        log(f"::error::{error}")
        sys.exit(1)
