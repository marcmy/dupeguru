# SPDX-License-Identifier: GPL-3.0-only
# SPDX-FileCopyrightText: 2026 Andrew Senetar and dupeGuru contributors
"""Regression tests for the isolated and distro-managed help build."""

import importlib.util
import os
import sys
import tempfile
import tomllib
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("dupeguru_build", ROOT / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class DocumentationLocks(unittest.TestCase):
    def test_app_lock_excludes_documentation_tools(self):
        with (ROOT / "pylock.toml").open("rb") as fp:
            lock = tomllib.load(fp)
        self.assertEqual(lock["requires-python"], ">=3.10")
        self.assertTrue({"sphinx", "docutils"}.isdisjoint(p["name"] for p in lock["packages"]))

    def test_documentation_lock_requires_modern_python_and_patched_docutils(self):
        self.assertTrue((ROOT / "pylock.docs.toml").is_file())
        with (ROOT / "pylock.docs.toml").open("rb") as fp:
            lock = tomllib.load(fp)
        self.assertEqual(lock["requires-python"], ">=3.13")
        packages = {p["name"]: p["version"] for p in lock["packages"]}
        self.assertIn("sphinx", packages)
        self.assertGreaterEqual(tuple(map(int, packages["docutils"].split("."))), (0, 23, 1))


class DocumentationRouting(unittest.TestCase):
    def test_cli_routes_documentation_mode(self):
        with patch.object(sys, "argv", ["build.py", "--modules"]):
            self.assertTrue(build.parse_args().modules)
        with patch.object(sys, "argv", ["build.py", "--doc", "--system-docs"]):
            options = build.parse_args()
            self.assertTrue(options.doc)
            self.assertTrue(options.system_docs)

    def test_cli_routes_site_in_system_docs_mode(self):
        with patch.object(sys, "argv", ["build.py", "--site", "--system-docs"]):
            options = build.parse_args()
            self.assertTrue(options.site)
            self.assertTrue(options.system_docs)

    def test_site_uses_locked_documentation_interpreter(self):
        with (
            patch.object(build, "docs_python", return_value=Path("docs-python")),
            patch.object(build.subprocess, "check_call") as call,
            patch.object(build, "prepare_help") as prepare,
        ):
            build.build_site()
            self.assertEqual(call.call_args.args[0][:3], ["docs-python", "-E", "-s"])
            self.assertEqual(call.call_args.args[0][-2:], ["--site", "--system-docs"])
            prepare.assert_not_called()

    def test_system_site_does_not_provision_docs_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = root / "build" / "site"
            site.mkdir(parents=True)
            (site / "stale.html").touch()
            with (
                patch.object(build, "docs_python") as provision,
                patch.object(build, "prepare_help"),
                patch.object(build, "doc_languages", return_value=["en", "de"]),
                patch.object(build, "Pool") as pool,
                chdir(root),
            ):

                def generate(worker, languages):
                    self.assertEqual(languages, ["en", "de"])
                    self.assertTrue(worker.keywords["website"])
                    site.mkdir(parents=True)
                    (site / "index.html").touch()
                    localized = site / "help" / "de"
                    localized.mkdir(parents=True)
                    (localized / "index.html").write_text("German", encoding="utf-8")

                pool.return_value.__enter__.return_value.map.side_effect = generate
                build.build_site(system_docs=True)
                provision.assert_not_called()
            self.assertFalse((site / "stale.html").exists())
            self.assertEqual((site / "help" / "de" / "index.html").read_text(), "German")
            self.assertIn(f'url={build.SITE_URL}"', (site / "help" / "en" / "index.html").read_text())
            self.assertIn(build.LATEST_RELEASE_URL, (site / "downloads" / "index.html").read_text())
            self.assertEqual((site / "CNAME").read_text(), f"{build.SITE_DOMAIN}\n")
            self.assertTrue((site / ".nojekyll").is_file())

    def test_fresh_environment_is_provisioned_and_synced(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (
                patch.object(build.shutil, "which", return_value="uv"),
                patch.object(build.subprocess, "check_call") as call,
            ):
                build.docs_python(root)
                self.assertEqual(call.call_args_list[0].args[0][:4], ["uv", "venv", "--python", "3.13"])
                self.assertIn("sync", call.call_args_list[1].args[0])

    def test_locked_help_uses_separate_python_and_synchronizes_existing_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = root / "build" / ".docs-env"
            python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            python.parent.mkdir(parents=True)
            python.touch()
            with (
                patch.object(build.shutil, "which", return_value="uv"),
                patch.object(build.subprocess, "check_call") as call,
            ):
                self.assertEqual(build.docs_python(root), python)
                call.assert_called_once_with(
                    [
                        "uv",
                        "--preview-features",
                        "pylock",
                        "pip",
                        "sync",
                        "--no-build",
                        "--python",
                        str(python),
                        str(root / "pylock.docs.toml"),
                    ]
                )

    def test_system_doc_mode_never_provisions_environment(self):
        with patch.object(build, "docs_python") as provision, patch.object(build, "build_one_help") as worker:
            build.build_help(all_languages=False, system_docs=True)
            provision.assert_not_called()
            worker.assert_called_once_with("en", write_files=True)

    def test_locked_help_fails_closed_when_uv_is_missing(self):
        with patch.object(build.shutil, "which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "uv"):
                build.docs_python(ROOT)

    def test_locked_help_calls_worker_using_documentation_interpreter(self):
        with (
            patch.object(build, "docs_python", return_value=Path("docs-python")),
            patch.object(build.subprocess, "check_call") as call,
            patch.object(build, "build_one_help") as worker,
        ):
            build.build_help(all_languages=False)
            self.assertEqual(call.call_args.args[0][:3], ["docs-python", "-E", "-s"])
            self.assertIn("--system-docs", call.call_args.args[0])
            self.assertIn("--doc", call.call_args.args[0])
            worker.assert_not_called()


if __name__ == "__main__":
    unittest.main()
