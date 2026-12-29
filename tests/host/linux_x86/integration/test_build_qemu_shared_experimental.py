# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the isolated shared-TB patch preparation path."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[4]
BUILDER = ROOT / "scripts/build-qemu-shared-experimental.sh"
PINNED = "698104725efad4b29079d857dfdebbd804e34c99"


def run_git(repository: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repository), *arguments],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


class SharedQemuPrepareTest(unittest.TestCase):
    def test_missing_pinned_commit_fails_without_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory) / "empty.git"
            subprocess.run(["git", "init", "--bare", str(repository)], check=True,
                           capture_output=True)
            result = subprocess.run(
                ["sh", str(BUILDER), "--prepare-only", str(repository)],
                capture_output=True,
                text=True,
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"missing pinned commit {PINNED}", result.stderr)

    @unittest.skipUnless(
        os.environ.get("IDROID_QEMU_TEST_REPOSITORY")
        or (ROOT / "build/host-kernel-tools/qemu/.git").exists(),
        "local QEMU Git object store is unavailable",
    )
    def test_prepare_only_archives_pinned_commit_and_preserves_checkout(self) -> None:
        repository = Path(
            os.environ.get("IDROID_QEMU_TEST_REPOSITORY",
                           ROOT / "build/host-kernel-tools/qemu")
        ).resolve()
        before = run_git(repository, "status", "--porcelain=v1", "--untracked-files=all")
        tree = run_git(repository, "rev-parse", f"{PINNED}^{{tree}}")
        with tempfile.TemporaryDirectory(prefix="idroid-qemu-prepare-test-") as output:
            result = subprocess.run(
                ["sh", str(BUILDER), "--prepare-only", str(repository)],
                env=dict(os.environ, IDROID_QEMU_BUILD_ROOT=str(Path(output) / "build output")),
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            lines = dict(line.split(": ", 1) for line in result.stdout.splitlines()
                         if ": " in line)
            source = Path(lines["Prepared source"])
            manifest = Path(lines["Manifest"]).read_text()
            self.assertFalse((source / ".git").exists())
            self.assertTrue((source / "accel/tcg/idroid-shared-tb.c").is_file())
            self.assertTrue((source / "accel/tcg/idroid-shared-store.c").is_file())
            self.assertIn(f"base_commit={PINNED}\n", manifest)
            self.assertIn(f"base_tree={tree}\n", manifest)
            self.assertIn("source_origin=git archive of pinned commit", manifest)
        after = run_git(repository, "status", "--porcelain=v1", "--untracked-files=all")
        self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
