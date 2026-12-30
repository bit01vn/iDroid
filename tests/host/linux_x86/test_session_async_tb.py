# SPDX-License-Identifier: GPL-3.0-or-later
"""Host-only session lifecycle checks for optional async shared-TB service."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from tools.linux_x86.linux_session import LinuxSession
from tools.linux_x86.shared_tb.session_async import (
    cleanup_owned_runtime,
    create_runtime_directory,
    probe_qemu,
    stop_writer,
)


REPOSITORY = Path(__file__).resolve().parents[3]


class AsyncSessionLifecycleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build_directory = tempfile.TemporaryDirectory(prefix="idroid-async-writer-build-")
        cls.writer = Path(cls.build_directory.name) / "shared-tb-writer"
        subprocess.run([str(REPOSITORY / "scripts/build-shared-tb-writer.sh"), str(cls.writer)],
                       check=True, timeout=20)

    @classmethod
    def tearDownClass(cls):
        cls.build_directory.cleanup()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="idroid-async-session-")
        self.directory = Path(self.temporary.name)
        self.state = self.directory / "state"
        self.root = self.directory / "root"
        self.state.mkdir()
        self.root.mkdir()
        self.translator = self.directory / "fake-qemu"
        self.log = self.directory / "qemu-env.log"
        self._write_translator("idroid-async-tb-v1")
        self.environment = dict(
            os.environ,
            IDROID_X86_STATE=str(self.state),
            IDROID_X86_RUNTIME_DIR=str(self.directory / "runtime"),
            IDROID_QEMU_AARCH64=str(self.translator),
            IDROID_IKERNEL="/bin/true",
            IDROID_EXEC_HELPER="/bin/true",
            IDROID_FWPREP="/bin/true",
            IDROID_SESSION_TB_WRITER=str(self.writer),
            IDROID_ASYNC_TEST_LOG=str(self.log),
        )

    def tearDown(self):
        self.command("session", "stop")
        self.temporary.cleanup()

    def _write_translator(self, protocol):
        probe = (f"printf '%s\\n' {protocol}; exit 0" if protocol is not None
                 else "printf 'old qemu\\n' >&2; exit 2")
        self.translator.write_text(
            "#!/bin/sh\n"
            "if [ \"${1:-}\" = '-idroid-async-tb-probe' ]; then\n"
            f"  {probe}\n"
            "fi\n"
            "printf '%s|%s|%s\\n' \"${IDROID_QEMU_ASYNC_TB-unset}\" "
            "\"${IDROID_QEMU_ASYNC_CORE_STORE-unset}\" \"${IDROID_QEMU_ASYNC_DIR-unset}\" "
            f">> {str(self.log)!r}\n"
            "exec sleep 60\n"
        )
        self.translator.chmod(0o755)

    def command(self, *arguments):
        return subprocess.run(
            ["sh", str(REPOSITORY / "scripts/idroid-x86"), *arguments],
            env=self.environment, capture_output=True, text=True, timeout=12,
        )

    def start(self, *extra):
        return self.command("session", "start", "--root", str(self.root),
                            "--web-port", "0", "--no-host-network",
                            "--shared-tb-multi", "--shared-tb-async", *extra)

    def test_async_start_probes_qemu_starts_real_writer_and_stops_safely(self):
        result = self.start()
        self.assertEqual(result.returncode, 0, result.stderr)
        state = json.loads((self.state / "session.json").read_text())
        self.assertTrue(state["shared_tb_async_requested"])
        self.assertIn("Shared TB:      async requested", result.stdout)
        self.assertNotIn("Shared TB:      disabled", result.stdout)
        writer = state["shared_tb_async_writer"]
        self.assertTrue(writer["ready"])
        self.assertEqual(writer["start"], LinuxSession(self.state).identity(writer["pid"]))
        store = Path(state["shared_tb_store"])
        self.assertEqual(store, self.directory / "cache/tb_multi/async-v1/shared_core.tb")
        self.assertTrue(store.is_file())
        self.assertEqual(store.stat().st_mode & 0o777, 0o600)
        self.assertIn("1|" + str(store) + "|" + writer["directory"], self.log.read_text())
        socket_path = Path(writer["directory"]) / "writer.sock"
        self.assertTrue(socket_path.is_socket())
        self.assertEqual(socket_path.stat().st_mode & 0o777, 0o600)
        stop = self.command("session", "stop")
        self.assertEqual(stop.returncode, 0, stop.stderr)
        self.assertFalse(socket_path.exists())
        self.assertFalse(Path(writer["directory"]).exists())
        self.assertTrue(store.exists(), "persistent async cache must survive session stop")

    def test_async_start_with_shared_tb_dir_isolates_cache(self):
        custom_dir = self.directory / "custom-tb-cache"
        result = self.start("--shared-tb-dir", str(custom_dir))
        self.assertEqual(result.returncode, 0, result.stderr)
        state = json.loads((self.state / "session.json").read_text())
        self.assertEqual(Path(state["shared_tb_dir"]), custom_dir.resolve())
        store = Path(state["shared_tb_store"])
        self.assertEqual(store, custom_dir.resolve() / "shared_core.tb")
        self.assertTrue(store.is_file())
        self.assertFalse((self.root.parent / "cache").exists())
        self.assertIn(f"1|{store}|", self.log.read_text())

    def test_missing_daemon_keeps_async_private_intent_and_cleans_runtime_dir(self):
        self.environment["IDROID_SESSION_TB_WRITER"] = str(self.directory / "missing-writer")
        result = self.start()
        self.assertEqual(result.returncode, 0, result.stderr)
        state = json.loads((self.state / "session.json").read_text())
        writer = state["shared_tb_async_writer"]
        self.assertIn("missing executable", writer["reason"])
        self.assertTrue(self.log.read_text().startswith("1|"))
        runtime = Path(writer["directory"])
        self.assertTrue(runtime.is_dir())
        self.assertFalse((runtime / "writer.sock").exists())
        self.assertEqual(self.command("session", "stop").returncode, 0)
        self.assertFalse(runtime.exists())

    def test_old_qemu_probe_fails_before_writer_or_session_start(self):
        self._write_translator(None)
        result = self.start()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("lacks async shared TB protocol", result.stderr)
        self.assertFalse((self.state / "session.json").exists())
        self.assertFalse((self.directory / "cache").exists())
        self.assertFalse(self.log.exists())

    def test_flag_requires_multi_and_inherited_async_environment_is_cleared(self):
        result = self.command("session", "start", "--root", str(self.root),
                              "--web-port", "0", "--no-host-network", "--shared-tb-async")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("requires --shared-tb-multi", result.stderr)
        self.environment["IDROID_QEMU_ASYNC_TB"] = "1"
        self.environment["IDROID_QEMU_ASYNC_CORE_STORE"] = "/stale/store"
        self.environment["IDROID_QEMU_ASYNC_DIR"] = "/stale/socket-dir"
        ordinary = self.command("session", "start", "--root", str(self.root),
                                "--web-port", "0", "--no-host-network")
        self.assertEqual(ordinary.returncode, 0, ordinary.stderr)
        self.assertNotIn("shared_tb_async_requested", json.loads((self.state / "session.json").read_text()))
        self.assertTrue(self.log.read_text().startswith("unset|"))

    def test_dead_optional_writer_does_not_make_guest_session_mandatory_failure(self):
        result = self.start()
        self.assertEqual(result.returncode, 0, result.stderr)
        state = json.loads((self.state / "session.json").read_text())
        writer = state["shared_tb_async_writer"]
        pidfd = os.pidfd_open(writer["pid"], 0)
        try:
            signal.pidfd_send_signal(pidfd, signal.SIGKILL)
        finally:
            os.close(pidfd)
        deadline = time.monotonic() + 2
        while LinuxSession(self.state).identity(writer["pid"]) == writer["start"] and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIn("RUNNING", self.command("status").stdout)
        self.assertIn("Async TB writer: unavailable", self.command("status").stdout)

    def test_cleanup_leaves_replaced_socket_inode_and_directory(self):
        runtime = create_runtime_directory(self.state)
        path = Path(runtime["directory"]) / "writer.sock"
        first = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        first.bind(str(path))
        path.chmod(0o600)
        original = path.lstat()
        runtime["socket_dev"] = original.st_dev
        runtime["socket_ino"] = original.st_ino
        runtime["socket_ctime_ns"] = original.st_ctime_ns
        first.close()
        path.unlink()
        replacement = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        replacement.bind(str(path))
        path.chmod(0o600)
        cleanup_owned_runtime(runtime)
        self.assertTrue(path.exists())
        self.assertTrue(Path(runtime["directory"]).exists())
        replacement.close()

    def test_stop_with_stale_identity_never_signals_reused_pid(self):
        process = subprocess.Popen(["sleep", "5"], start_new_session=True)
        runtime = create_runtime_directory(self.state)
        record = {**runtime, "pid": process.pid, "start": "wrong-generation"}
        stop_writer(record, LinuxSession(self.state).identity)
        self.assertIsNone(process.poll())
        process.terminate()
        process.wait(timeout=2)

    def test_stop_waits_for_producers_before_writer_and_preserves_on_survivor(self):
        session = LinuxSession(self.state)
        events = []
        session.terminate = lambda process: events.append("terminate")
        session._terminate_scratch_processes = lambda: events.append("producers") or True
        writer = {"pid": 999999, "start": "stale"}
        with patch("tools.linux_x86.linux_session.stop_writer",
                   side_effect=lambda *_args: events.append("writer")):
            session.stop({"ikernel": {"pid": 999999}, "shared_tb_async_writer": writer})
        self.assertLess(events.index("producers"), events.index("writer"))

        preserved = {"shared_tb_async_requested": True,
                     "shared_tb_async_writer": {"pid": 999999, "start": "same"}}
        session.record.write_text(json.dumps(preserved))
        events.clear()
        session.terminate = lambda process: events.append("terminate")
        session._terminate_scratch_processes = lambda: False
        with patch("tools.linux_x86.linux_session.stop_writer") as stop:
            with self.assertRaisesRegex(RuntimeError, "producers remain alive"):
                session.stop(preserved)
        stop.assert_not_called()
        self.assertEqual(json.loads(session.record.read_text()), preserved)

    def test_start_rollback_persists_writer_identity_when_teardown_is_incomplete(self):
        session = LinuxSession(self.state)
        state = {"shared_tb_async_requested": True,
                 "shared_tb_async_writer": {"pid": 424242, "start": "test-generation",
                                            "directory": str(self.state / "runtime")}}
        with patch.object(session, "stop", side_effect=RuntimeError("producer survivor")):
            with self.assertRaisesRegex(RuntimeError, "metadata was preserved"):
                session._rollback_start(state, [], RuntimeError("startup failed"))
        self.assertEqual(json.loads(session.record.read_text()), state)
        self.assertEqual((self.state / "shared-tb-writer.pid").read_text(), "424242")


if __name__ == "__main__":
    unittest.main()
