#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check opt-in QEMU trace events with an original synthetic ARM64 workload."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from probe_translation_cache import TranslationCacheProbe


class TcgDiagnostics(unittest.TestCase):
    def test_individual_invalidation_is_not_a_full_flush(self):
        root = Path(__file__).resolve().parents[1]
        translator = Path(os.environ.get(
            "IDROID_QEMU_AARCH64", root / "build/host-kernel-tools/qemu-user-build/qemu-aarch64"))
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            executable = directory / "indirect"
            subprocess.run([os.environ.get("AARCH64_CC", "aarch64-linux-gnu-gcc"),
                            "-O2", "-static", str(root / "tests/host/linux_x86/"
                                                  "translated_indirect_dispatch_test.c"),
                            "-o", str(executable)], check=True)
            environment = os.environ.copy()
            environment.update({"QEMU_LOG": "trace:tb_flush,trace:idroid_invalidation_batch,"
                                            "trace:idroid_capacity_flush",
                                "QEMU_LOG_FILENAME": str(directory / "trace-%d.log")})
            subprocess.run([str(translator), "-tb-size", "64", str(executable)],
                           env=environment, check=True, timeout=30, stdout=subprocess.DEVNULL)
            data = "".join(path.read_text() for path in directory.glob("trace-*.log"))
            self.assertIn("idroid_invalidation_batch blocks: 1024", data)
            self.assertNotIn("idroid_capacity_flush", data)
            self.assertNotIn("tb_flush", data)

    def test_capacity_and_timing_events(self):
        translator = Path(os.environ.get(
            "IDROID_QEMU_AARCH64", Path(__file__).resolve().parents[1] /
            "build/host-kernel-tools/qemu-user-build/qemu-aarch64"))
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            probe = TranslationCacheProbe(translator, 131000, 3, 30)
            executable = directory / "workload"
            executable.write_bytes(probe.executable_image())
            executable.chmod(0o755)
            for size in (16, 64):
                trace = directory / f"{size}-%d.log"
                with patch.dict(os.environ, {
                    "QEMU_LOG": "trace:tb_flush,trace:tb_gen_code_buffer_overflow,"
                                "trace:idroid_translation_batch,trace:idroid_parallel_flush,"
                                "trace:idroid_capacity_flush",
                    "QEMU_LOG_FILENAME": str(trace),
                }):
                    probe.measure(size, executable)
                logs = list(directory.glob(f"{size}-*.log"))
                self.assertEqual(len(logs), 1)
                data = logs[0].read_text()
                self.assertIn("idroid_translation_batch attempts: 1024", data)
                self.assertLessEqual(data.count("idroid_translation_batch"), 128)
                self.assertNotIn("idroid_parallel_flush", data)
                if size == 16:
                    self.assertIn("tb_gen_code_buffer_overflow reason: tcg_tb_alloc", data)
                    self.assertIn("tb_flush", data)
                    self.assertEqual(data.count("idroid_capacity_flush"), data.count("tb_flush"))
                else:
                    self.assertNotIn("tb_flush", data)

    def test_parallel_transition_is_distinct_from_capacity(self):
        translator = Path(os.environ.get(
            "IDROID_QEMU_AARCH64", Path(__file__).resolve().parents[1] /
            "build/host-kernel-tools/qemu-user-build/qemu-aarch64"))
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory / "threads.c"
            executable = directory / "threads"
            source.write_text("#include <pthread.h>\n"
                              "static void *run(void *p) { return p; }\n"
                              "int main(void) { pthread_t t; "
                              "return pthread_create(&t, 0, run, 0) || pthread_join(t, 0); }\n")
            subprocess.run([os.environ.get("AARCH64_CC", "aarch64-linux-gnu-gcc"),
                            "-static", "-pthread", str(source), "-o", str(executable)],
                           check=True)
            environment = os.environ.copy()
            environment.update({"QEMU_LOG": "trace:tb_flush,trace:idroid_parallel_flush,"
                                            "trace:tb_gen_code_buffer_overflow,"
                                            "trace:idroid_capacity_flush",
                                "QEMU_LOG_FILENAME": str(directory / "trace-%d.log")})
            subprocess.run([str(translator), str(executable)], env=environment,
                           check=True, timeout=30)
            data = "".join(path.read_text() for path in directory.glob("trace-*.log"))
            self.assertIn("idroid_parallel_flush reason: begin_parallel_context", data)
            self.assertIn("tb_flush", data)
            self.assertNotIn("tb_gen_code_buffer_overflow", data)
            self.assertNotIn("idroid_capacity_flush", data)


if __name__ == "__main__":
    unittest.main()
