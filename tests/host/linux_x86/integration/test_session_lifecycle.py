# SPDX-License-Identifier: GPL-3.0-or-later
"""Firmware-free CLI lifecycle regressions; run on Linux."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

REPOSITORY = Path(__file__).resolve().parents[4]


class SessionLifecycleTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="idroid-session-test-")
        self.directory = Path(self.temporary.name)
        self.state = self.directory / "state"
        self.state.mkdir()
        self.root = self.directory / "root"
        self.root.mkdir()
        self.translator = self.directory / "translator"
        self.translator.write_text("#!/bin/sh\nexec sleep 60\n")
        self.translator.chmod(0o755)
        self.environment = dict(os.environ, IDROID_X86_STATE=str(self.state),
                                IDROID_X86_RUNTIME_DIR=str(self.directory / "runtime"),
                                IDROID_QEMU_AARCH64=str(self.translator),
                                IDROID_IKERNEL="/bin/true", IDROID_EXEC_HELPER="/bin/true",
                                IDROID_FWPREP="/bin/true")

    def tearDown(self):
        self.command("session", "stop")
        self.temporary.cleanup()

    def command(self, *arguments):
        return subprocess.run(["sh", str(REPOSITORY / "scripts/idroid-x86"), *arguments],
                              env=self.environment, capture_output=True, text=True, timeout=10)

    def start(self):
        return self.command("session", "start", "--root", str(self.root), "--web-port", "0")

    def test_unowned_pid_is_not_running_or_killed(self):
        unrelated = subprocess.Popen(["sleep", "60"])
        try:
            (self.state / "ikernel.pid").write_text(str(unrelated.pid))
            self.assertIn("UNVERIFIED", self.command("status").stdout)
            self.assertNotEqual(self.command("session", "stop").returncode, 0)
            self.assertTrue((self.state / "ikernel.pid").exists())
            self.assertNotEqual(self.start().returncode, 0)
            self.assertIsNone(unrelated.poll())
        finally:
            unrelated.terminate()
            unrelated.wait()

    def test_duplicate_start_preserves_scratch_and_process(self):
        self.assertEqual(self.start().returncode, 0)
        marker = self.state / "scratch" / "preserve"
        marker.write_text("owned data")
        first_pid = (self.state / "ikernel.pid").read_text()
        self.assertEqual(self.start().returncode, 0)
        self.assertEqual(marker.read_text(), "owned data")
        self.assertEqual((self.state / "ikernel.pid").read_text(), first_pid)
        self.assertIn("RUNNING", self.command("status").stdout)

    def test_concurrent_starts_share_one_process(self):
        command = ["sh", str(REPOSITORY / "scripts/idroid-x86"), "session", "start",
                   "--root", str(self.root), "--web-port", "0"]
        first = subprocess.Popen(command, env=self.environment, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
        second = subprocess.Popen(command, env=self.environment, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
        first_output = first.communicate(timeout=10)
        second_output = second.communicate(timeout=10)
        self.assertEqual(first.returncode, 0, first_output)
        self.assertEqual(second.returncode, 0, second_output)
        self.assertIn("already running", first_output[0] + second_output[0])

    def test_stop_preserves_scratch(self):
        self.assertEqual(self.start().returncode, 0)
        marker = self.state / "scratch" / "preserve"
        marker.write_text("owned data")
        self.assertEqual(self.command("session", "stop").returncode, 0)
        self.assertEqual(marker.read_text(), "owned data")
        self.assertIn("STOPPED", self.command("status").stdout)

    def test_start_requires_explicit_root(self):
        result = self.command("session", "start", "--web-port", "0")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.state / "session.json").exists())

    def test_malformed_record_never_signals_unrelated_process(self):
        unrelated = subprocess.Popen(["sleep", "60"])
        try:
            (self.state / "session.json").write_text("[]")
            self.assertIn("STOPPED", self.command("status").stdout)
            self.assertEqual(self.command("session", "stop").returncode, 0)
            self.assertIsNone(unrelated.poll())
        finally:
            unrelated.terminate()
            unrelated.wait()

    def test_translation_cache_option_reaches_only_started_process(self):
        output = self.directory / "cache-value"
        self.environment.update(IDROID_CACHE_TEST_OUTPUT=str(output), QEMU_TB_SIZE="32")
        self.translator.write_text('#!/bin/sh\nprintf "%s" "$QEMU_TB_SIZE" > "$IDROID_CACHE_TEST_OUTPUT"\nexec sleep 60\n')
        result = self.command("session", "start", "--root", str(self.root),
                              "--web-port", "0", "--translation-cache-mib", "8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(output.read_text(), "8")
        self.assertEqual(self.environment["QEMU_TB_SIZE"], "32")

    def test_translation_cache_preserves_environment_override(self):
        output = self.directory / "cache-value"
        self.environment.update(IDROID_CACHE_TEST_OUTPUT=str(output), QEMU_TB_SIZE="32")
        self.translator.write_text('#!/bin/sh\nprintf "%s" "$QEMU_TB_SIZE" > "$IDROID_CACHE_TEST_OUTPUT"\nexec sleep 60\n')
        self.assertEqual(self.start().returncode, 0)
        self.assertEqual(output.read_text(), "32")

    def test_translation_cache_option_controls_actual_translator_argument(self):
        output = self.directory / "cache-argument"
        self.environment["IDROID_CACHE_TEST_OUTPUT"] = str(output)
        self.translator.write_text('#!/bin/sh\nwhile [ "$#" -gt 0 ]; do\n'
            'if [ "$1" = "-tb-size" ]; then shift; printf "%s" "$1" > "$IDROID_CACHE_TEST_OUTPUT"; break; fi\n'
            'shift\ndone\nexec sleep 60\n')
        result = self.command("session", "start", "--root", str(self.root),
                              "--web-port", "0", "--translation-cache-mib", "32")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(output.read_text(), "32")

    def test_translation_cache_rejects_nonpositive_size(self):
        result = self.command("session", "start", "--root", str(self.root),
                              "--web-port", "0", "--translation-cache-mib", "0")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.state / "session.json").exists())

    def test_early_exit_is_failed_start(self):
        self.translator.write_text("#!/bin/sh\nexit 7\n")
        result = self.start()
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("RUNNING", result.stdout)
        self.assertIn("STOPPED", self.command("status").stdout)

    def test_stop_terminates_setsid_descendants(self):
        import time
        pid_file = self.directory / "child.pid"
        self.translator.write_text(
            '#!/bin/sh\n'
            f'setsid sleep 60 >/dev/null 2>&1 & echo $! > "{pid_file}"\n'
            'exec sleep 60\n'
        )
        # Ensure cmdline of setsid child contains --scratch <scratch> by passing it to a wrapper
        # Wait: `setsid sleep 60` won't have `--scratch` in cmdline unless we pass `--scratch`!
        # In real ikernel, child processes are forked from qemu-aarch64 ... ikernel --scratch <dir>.
        self.translator.write_text(
            '#!/bin/sh\n'
            'scratch=""\n'
            'prev=""\n'
            'for arg in "$@"; do\n'
            '  if [ "$prev" = "--scratch" ]; then scratch="$arg"; fi\n'
            '  prev="$arg"\n'
            'done\n'
            f'setsid sh -c \'exec sleep 60 --scratch "$1"\' _ "$scratch" >/dev/null 2>&1 & echo $! > "{pid_file}"\n'
            'exec sleep 60\n'
        )
        result = self.start()
        self.assertEqual(result.returncode, 0, result.stderr)
        deadline = time.monotonic() + 3.0
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(pid_file.exists())
        child_pid = int(pid_file.read_text().strip())
        try:
            self.assertEqual(self.command("session", "stop").returncode, 0)
            # Reap check: process must no longer exist (or be a zombie)
            alive = True
            try:
                stat = Path(f"/proc/{child_pid}/stat").read_text().rsplit(")", 1)[1].split()
                alive = stat[0] not in ("Z", "X")
            except OSError:
                alive = False
            self.assertFalse(alive, f"setsid child {child_pid} survived session stop")
        finally:
            try:
                os.kill(child_pid, 9)
            except ProcessLookupError:
                pass


if __name__ == "__main__":
    unittest.main()
