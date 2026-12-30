# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in async QEMU/ikernel smoke using only the generated Mach-O fixture root."""
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import tempfile
import time
import unittest

from tools.linux_x86.infrastructure.adapters.synthetic_macho_fixture_writer_adapter import (
    SyntheticMachoFixtureWriterAdapter,
)


ROOT = Path(__file__).resolve().parents[4]
QEMU_VALUE = os.environ.get("IDROID_ASYNC_QEMU")
EXPECTED = "IDROID_HOST_KERNEL_MACHO_OK pid=100"


@unittest.skipUnless(QEMU_VALUE, "set IDROID_ASYNC_QEMU to an isolated async QEMU binary")
class AsyncIkernelSyntheticSmokeTest(unittest.TestCase):
    def test_cold_warm_and_writer_down(self):
        qemu = Path(QEMU_VALUE).resolve()
        ikernel = ROOT / "build/linux-arm64/ikernel"
        helper = ROOT / "build/native-exec-validation/exec-validation-helper"
        for binary in (qemu, ikernel, helper):
            self.assertTrue(binary.is_file() and os.access(binary, os.X_OK),
                            f"missing executable for opt-in smoke: {binary}")
        probe = subprocess.run([str(qemu), "-idroid-async-tb-probe"],
                               capture_output=True, text=True, timeout=5)
        self.assertEqual((probe.returncode, probe.stdout.strip()), (0, "idroid-async-tb-v1"),
                         probe.stderr)

        with tempfile.TemporaryDirectory(prefix="idroid-async-ikernel-smoke-") as temp:
            base = Path(temp)
            root, scratch = base / "root", base / "scratch"
            scratch.mkdir(mode=0o700)
            SyntheticMachoFixtureWriterAdapter().write_smoke_root(root)
            socket_dir = base / "runtime"
            socket_dir.mkdir(mode=0o700)
            cache_dir = base / "cache" / "tb_multi" / "async-v1"
            cache_dir.mkdir(parents=True, mode=0o700)
            store = cache_dir / "shared_core.tb"
            writer_binary = base / "writer-daemon"
            subprocess.run([str(ROOT / "scripts/build-shared-tb-writer.sh"), str(writer_binary)],
                           check=True, timeout=20)
            writer = subprocess.Popen([str(writer_binary), str(socket_dir), str(store)],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                      text=True, start_new_session=True)
            try:
                self._wait_ready(writer)
                environment = {key: value for key, value in os.environ.items()
                               if not key.startswith("IDROID_QEMU_")}
                environment.update(
                    IDROID_QEMU_ASYNC_TB="1",
                    IDROID_QEMU_ASYNC_DIR=str(socket_dir),
                    IDROID_QEMU_ASYNC_CORE_STORE=str(store),
                    IDROID_QEMU_SHARED_TB_MULTI="1",
                    IDROID_QEMU_SHARED_TB_DIR=str(cache_dir),
                    IDROID_QEMU_PORTABLE_TB="1",
                    IDROID_QEMU_PRECACHE="1",
                    IDROID_QEMU_SHARED_TB_TRACE="1",
                )
                if os.environ.get("IDROID_TEST_FD_OWNERSHIP") == "1":
                    environment["IDROID_QEMU_FD_OWNERSHIP"] = "1"
                command = [str(qemu), "-cpu", "max,pauth=off", "-tb-size", "16", str(ikernel),
                           "--syscall-user-dispatch", "--exec-validation-helper", str(helper),
                           "--root", str(root), "--scratch", str(scratch), "--panel-port", "0",
                           "/bin/hello"]
                cold = self._run(command, environment)
                self._wait_for_store(store)
                warm = self._run(command, environment)
                self._stop_writer(writer)
                writer = None
                before_writer_down = store.read_bytes()
                writer_down = self._run(command, environment)
                self.assertEqual(store.read_bytes(), before_writer_down,
                                 "writer-down execution changed the persistent TB store")
                self.assertGreater(self._counter(cold.stderr, "sent"), 0,
                                   "cold run did not enqueue async TB records")
                self.assertGreater(self._counter(warm.stderr, "prehit"), 0,
                                   "warm run did not report any pretranslation hits")
                self.assertGreater(store.stat().st_size, 4096)
            finally:
                if writer is not None:
                    self._stop_writer(writer)

    @staticmethod
    def _wait_ready(writer):
        deadline = time.monotonic() + 5
        output = bytearray()
        while time.monotonic() < deadline and writer.poll() is None:
            ready, _, _ = select.select([writer.stderr], [], [], 0.1)
            if ready:
                chunk = os.read(writer.stderr.fileno(), 4096)
                if not chunk:
                    break
                output.extend(chunk)
                if b"\n" in output:
                    break
        if output.split(b"\n", 1)[0] != b"ready":
            if writer.poll() is None:
                writer.kill()
            _stdout, stderr = writer.communicate(timeout=5)
            raise AssertionError(f"async TB writer failed readiness: {output!r} {stderr}")

    @staticmethod
    def _run(command, environment):
        process = subprocess.Popen(command, env=environment, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            stdout, stderr = process.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            stdout, stderr = process.communicate(timeout=5)
            raise AssertionError(f"synthetic ikernel smoke timed out: {stderr[-1500:]}")
        result = subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
        if result.returncode or result.stdout.strip() != EXPECTED:
            raise AssertionError(
                f"synthetic ikernel smoke failed rc={result.returncode} "
                f"stdout={result.stdout!r} stderr={result.stderr[-1500:]}"
            )
        return result

    @staticmethod
    def _stop_writer(writer):
        if writer.poll() is not None:
            writer.communicate(timeout=2)
            return
        writer.terminate()
        try:
            writer.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            writer.kill()
            writer.communicate(timeout=3)

    @staticmethod
    def _counter(stderr, name):
        if name == "prehit":
            return sum(int(value) for value in re.findall(
                r"idroid-shared-tb summary prehit=(\d+)", stderr))
        return sum(int(value) for value in re.findall(
            rf"idroid-async-tb pid=\d+ sent=(\d+) dropped=\d+ full=\d+", stderr))

    @staticmethod
    def _wait_for_store(store):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if store.stat().st_size > 4096:
                return
            time.sleep(0.01)
        raise AssertionError("async writer did not persist any records after cold smoke")


if __name__ == "__main__":
    unittest.main()
