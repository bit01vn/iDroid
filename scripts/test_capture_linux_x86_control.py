#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Focused tests for read-only control-manifest identity and unknown handling."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("capture_linux_x86_control.py")
SPEC = importlib.util.spec_from_file_location("capture_control", SCRIPT)
capture_control = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(capture_control)


class ControlManifestTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.proc = self.root / "proc"
        self.proc.mkdir()
        (self.proc / "sys/kernel/random").mkdir(parents=True)
        self.boot = "test-boot-id"
        (self.proc / "sys/kernel/random/boot_id").write_text(self.boot)

    def tearDown(self):
        self.temp.cleanup()

    def fake_process(self, pid=123, ticks=77, argv=()):
        base = self.proc / str(pid)
        base.mkdir()
        tail = ["0"] * 20
        tail[0] = "S"
        tail[19] = str(ticks)
        (base / "stat").write_text(f"{pid} (fake process) " + " ".join(tail))
        executable = self.root / "fake-executable"
        executable.write_bytes(b"test executable")
        (base / "exe").symlink_to(executable)
        (base / "cmdline").write_bytes(b"\0".join(os.fsencode(x) for x in argv) + b"\0")
        (base / "status").write_text("Cpus_allowed_list:\t0-3\n")
        (base / "maps").write_text("")
        return {"pid": pid, "start": f"{self.boot}:{ticks}"}

    def test_pid_reuse_is_an_error_not_a_zero_or_unknown_measurement(self):
        record = self.fake_process(ticks=77)
        record["start"] = f"{self.boot}:76"
        with self.assertRaises(capture_control.IdentityError):
            capture_control.capture_process("ikernel", record, self.proc)

    def test_missing_pid_is_explicitly_unknown(self):
        result = capture_control.capture_process(
            "gpu-host", {"pid": 987, "start": f"{self.boot}:2"}, self.proc)
        self.assertEqual(result["identity_status"], "unavailable")
        self.assertEqual(result["reason"], "proc identity unavailable")

    def test_ikernel_payload_path_and_hash_come_from_exact_argv(self):
        payload = self.root / "ikernel"
        payload.write_bytes(b"ikernel payload bytes")
        record = self.fake_process(argv=("/usr/bin/qemu", str(payload), "--root", "/opaque/root"))
        result = capture_control.capture_process("ikernel", record, self.proc)
        self.assertEqual(result["expected_identity"], f"{self.boot}:77")
        self.assertEqual(result["argv"], ["/usr/bin/qemu", str(payload), "--root", "/opaque/root"])
        self.assertEqual(result["payload"]["path"], str(payload))
        self.assertEqual(result["payload"]["sha256"], capture_control.digest(payload))

    def test_panel_source_is_labeled_disk_only_and_encoder_unknown_is_explicit(self):
        source = self.root / "web-panel.py"
        source.write_text("# local test source\n")
        record = self.fake_process(argv=("/usr/bin/python3", str(source)))
        result = capture_control.capture_process("web-panel", record, self.proc)
        self.assertFalse(result["panel_source_on_disk"]["loaded_source_proof"])
        self.assertEqual(result["panel_source_on_disk"]["sha256"], capture_control.digest(source))
        metrics = capture_control.panel_metrics(None)
        self.assertEqual(metrics["encoder"], {"unknown": "metrics unavailable"})

    def test_payload_path_absent_from_argv_is_unknown(self):
        result = capture_control.hash_argv_payload(["/usr/bin/qemu", "--root"],
                                                   "ikernel", label="payload")
        self.assertEqual(result, {"status": "unknown", "reason": "payload path absent from argv"})


if __name__ == "__main__":
    unittest.main()
