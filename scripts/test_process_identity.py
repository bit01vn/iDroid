# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for process identity snapshotting and transition classification."""
import os
from pathlib import Path
import tempfile
import unittest

from process_identity import (
    ProcessIdentity,
    classify_role_transitions,
    classify_transition,
    snapshot_process,
    snapshot_roles,
)


def _make_fake_proc(root: Path, pid: int, state: str = "S", start_time: str = "12345", exe: str | None = "/usr/bin/ikernel", boot_id: str = "boot-1") -> None:
    boot_path = root / "sys" / "kernel" / "random"
    boot_path.mkdir(parents=True, exist_ok=True)
    (boot_path / "boot_id").write_text(f"{boot_id}\n", encoding="utf-8")

    proc_dir = root / str(pid)
    proc_dir.mkdir(parents=True, exist_ok=True)
    # 20 fields after ')' with state at index 0 and starttime at index 19.
    after = [state] + ["0"] * 18 + [start_time, "0"]
    (proc_dir / "stat").write_text(f"{pid} (ikernel) {' '.join(after)}\n", encoding="utf-8")
    if exe is not None:
        os.symlink(exe, proc_dir / "exe")


class ProcessIdentityTest(unittest.TestCase):
    def test_snapshot_process_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc_root = Path(tmp)
            _make_fake_proc(proc_root, 42, state="S", start_time="98765", exe="/opt/ikernel", boot_id="abc-123")
            ident = snapshot_process(42, proc_root=proc_root)
            self.assertEqual(ident.status, "ok")
            self.assertEqual(ident.pid, 42)
            self.assertEqual(ident.start_time, "98765")
            self.assertEqual(ident.exe, "/opt/ikernel")
            self.assertEqual(ident.boot_id, "abc-123")
            self.assertIsNone(ident.reason)

    def test_snapshot_process_missing_pid(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc_root = Path(tmp)
            _make_fake_proc(proc_root, 42)
            self.assertEqual(snapshot_process(None, proc_root=proc_root).status, "unknown")
            missing = snapshot_process(999, proc_root=proc_root)
            self.assertEqual(missing.status, "unknown")
            self.assertIn("stat_unavailable", missing.reason or "")

    def test_snapshot_process_zombie_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc_root = Path(tmp)
            _make_fake_proc(proc_root, 42, state="Z")
            ident = snapshot_process(42, proc_root=proc_root)
            self.assertEqual(ident.status, "unknown")
            self.assertEqual(ident.reason, "process_state_Z")

    def test_snapshot_process_unreadable_exe(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc_root = Path(tmp)
            _make_fake_proc(proc_root, 42, exe=None)
            ident = snapshot_process(42, proc_root=proc_root)
            self.assertEqual(ident.status, "unknown")
            self.assertIn("exe_unreadable", ident.reason or "")

    def test_classify_transition(self):
        base = ProcessIdentity(pid=10, start_time="100", exe="/bin/a", boot_id="b1", status="ok")
        same = ProcessIdentity(pid=10, start_time="100", exe="/bin/a", boot_id="b1", status="ok")
        reused_pid = ProcessIdentity(pid=10, start_time="200", exe="/bin/a", boot_id="b1", status="ok")
        unknown = ProcessIdentity(pid=10, start_time=None, exe=None, boot_id="b1", status="unknown", reason="exited")

        self.assertEqual(classify_transition(base, same), "resumed")
        self.assertEqual(classify_transition(base, reused_pid), "new")
        self.assertEqual(classify_transition(base, unknown), "unknown")
        self.assertEqual(classify_transition(unknown, same), "unknown")

    def test_classify_role_transitions(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc_root = Path(tmp)
            _make_fake_proc(proc_root, 10, start_time="100", exe="/bin/ikernel")
            _make_fake_proc(proc_root, 20, start_time="200", exe="/bin/gpu-host")
            before = snapshot_roles({"ikernel": 10, "gpu_host": 20, "panel": None}, proc_root=proc_root)

            # Simulate gpu_host restarting with a new start_time
            (proc_root / "20" / "stat").unlink()
            (proc_root / "20" / "exe").unlink()
            _make_fake_proc(proc_root, 20, start_time="250", exe="/bin/gpu-host")
            after = snapshot_roles({"ikernel": 10, "gpu_host": 20, "panel": None}, proc_root=proc_root)

            transitions = classify_role_transitions(before, after)
            self.assertEqual(transitions, {"gpu_host": "new", "ikernel": "resumed", "panel": "unknown"})


if __name__ == "__main__":
    unittest.main()
