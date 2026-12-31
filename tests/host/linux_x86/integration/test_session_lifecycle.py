# SPDX-License-Identifier: GPL-3.0-or-later
"""Firmware-free CLI lifecycle regressions; run on Linux."""
import os
import json
import shlex
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.linux_x86.linux_session import default_translation_cache_mib

REPOSITORY = Path(__file__).resolve().parents[4]


class TranslationCacheSizingTest(unittest.TestCase):
    def test_cgroup_limit_bounds_host_memory(self):
        def read_text(path):
            if str(path) == "/proc/meminfo":
                return "MemTotal:       33554432 kB\n"
            return str(8 * 1024**3)

        with patch.object(Path, "read_text", read_text):
            self.assertEqual(default_translation_cache_mib(), 16)

        def medium_memory(path):
            if str(path) == "/proc/meminfo":
                return "MemTotal:       33554432 kB\n"
            return str(16 * 1024**3)

        with patch.object(Path, "read_text", medium_memory):
            self.assertEqual(default_translation_cache_mib(), 64)

        def ample_memory(path):
            if str(path) == "/proc/meminfo":
                return "MemTotal:       33554432 kB\n"
            return "max"

        with patch.object(Path, "read_text", ample_memory):
            self.assertEqual(default_translation_cache_mib(), 64)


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

    def test_native_session_uses_checkout_panel_instead_of_stale_runtime(self):
        if str(REPOSITORY).startswith("/mnt/"):
            self.skipTest("mounted repositories intentionally use staged panel")
        staged = self.directory / "runtime" / "bin"
        (staged / "idroid_web_panel").mkdir(parents=True)
        (staged / "idroid_web_panel" / "__init__.py").write_text("")
        (staged / "web-panel.py").write_text("raise SystemExit(37)\n")
        self.environment.pop("IDROID_SESSION_PANEL", None)
        result = self.command("session", "start", "--root", str(self.root),
                              "--web-port", "8089", "--no-host-network")
        self.assertEqual(result.returncode, 0, result.stderr)
        pid = int((self.state / "web-panel.pid").read_text())
        command = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        self.assertIn(os.fsencode(REPOSITORY / "docker/web-panel.py"), command)

    def test_shared_tb_defaults_to_root_sibling_cache_and_persists(self):
        self.environment.pop("IDROID_QEMU_SHARED_TB_STORE", None)
        result = self.command("session", "start", "--root", str(self.root),
                              "--web-port", "0", "--shared-tb")
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads((self.state / "session.json").read_text())
        pool = self.directory / "cache" / "shared_tb.pool"
        self.assertEqual(record["shared_tb_store"], str(pool))
        pool.write_bytes(b"retained")
        self.assertEqual(self.command("session", "stop").returncode, 0)
        self.assertEqual(pool.read_bytes(), b"retained")

    def test_shared_tb_store_override(self):
        pool = self.directory / "custom" / "custom.pool"
        self.environment["IDROID_QEMU_SHARED_TB_STORE"] = str(pool)
        result = self.command("session", "start", "--root", str(self.root),
                              "--web-port", "0", "--shared-tb")
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads((self.state / "session.json").read_text())
        self.assertEqual(record["shared_tb_store"], str(pool))
        self.assertTrue(pool.is_file())

    def test_status_reports_shared_tb_disabled(self):
        self.assertEqual(self.start().returncode, 0)
        output = self.command("status").stdout
        self.assertIn("Shared TB:      disabled", output)
        self.assertNotIn("Shared TB disk occupancy:", output)

    def test_status_reports_shared_tb_disk_occupancy(self):
        result = self.command("session", "start", "--root", str(self.root),
                              "--web-port", "0", "--shared-tb")
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads((self.state / "session.json").read_text())
        pool = Path(record["shared_tb_store"])
        pool.write_bytes(b"1234567")

        output = self.command("status").stdout
        self.assertIn("Shared TB:      enabled", output)
        self.assertIn(f"Shared TB store: {pool}", output)
        self.assertIn("Shared TB disk occupancy: 7 bytes", output)
        self.assertNotIn("capacity", output.lower())
        self.assertNotIn("RAM", output)

    def test_status_reports_missing_shared_tb_file_as_unavailable(self):
        result = self.command("session", "start", "--root", str(self.root),
                              "--web-port", "0", "--shared-tb")
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads((self.state / "session.json").read_text())
        Path(record["shared_tb_store"]).unlink()

        output = self.command("status").stdout
        self.assertIn("Shared TB:      enabled", output)
        self.assertIn("Shared TB disk occupancy: unavailable", output)

    def test_frame_trace_is_opt_in_and_forwarded(self):
        arguments = self.directory / "kernel-arguments"
        self.translator.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > "
                                   + shlex.quote(str(arguments)) + "\nexec sleep 60\n")
        self.environment["IDROID_SESSION_TRACE_TIMELINE"] = "1"
        self.assertEqual(self.start().returncode, 0)
        self.assertNotIn("--log\ntimeline\n", arguments.read_text())
        self.assertEqual(self.command("session", "stop").returncode, 0)
        result = self.command("session", "start", "--root", str(self.root),
                              "--web-port", "0", "--trace-timeline")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--log\ntimeline\n", arguments.read_text())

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

    def test_location_opt_in_wires_both_owned_processes(self):
        arguments = self.directory / "kernel-arguments"
        self.translator.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > "
                                   + shlex.quote(str(arguments)) + "\nexec sleep 60\n")
        viewer = self.directory / "viewer.py"
        viewer.write_text("import sys, time\nprint(sys.argv, flush=True)\ntime.sleep(60)\n")
        self.environment["IDROID_SESSION_PANEL"] = str(viewer)
        result = self.command("session", "start", "--root", str(self.root),
                              "--web-port", "8080", "--host-location", "--no-host-network")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--battery-socket\n" + str(self.state / "location.sock"), arguments.read_text())
        self.assertIn("--location-socket", (self.state / "web-panel.log").read_text())

    def test_location_requires_a_viewer(self):
        result = self.command("session", "start", "--root", str(self.root),
                              "--web-port", "0", "--host-location")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.state / "session.json").exists())

    def test_network_provider_runs_without_viewer_and_stops_with_session(self):
        result = self.start()
        self.assertEqual(result.returncode, 0, result.stderr)
        state = json.loads((self.state / "session.json").read_text())
        self.assertIn("host-network", state)
        self.assertNotIn("web-panel", state)
        self.assertTrue((self.directory / "network-v4").exists())
        self.assertEqual(self.command("session", "stop").returncode, 0)
        self.assertEqual((self.directory / "network-v4").read_bytes(), b"")
        self.assertEqual((self.directory / "network-dns").read_bytes(), b"")

    def test_network_provider_failure_rolls_back_owned_children(self):
        provider = self.directory / "failed-provider.py"
        provider.write_text("raise SystemExit(7)\n")
        self.environment["IDROID_SESSION_NETWORK"] = str(provider)
        result = self.start()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.state / "session.json").exists())
        self.assertFalse((self.state / "ikernel.pid").exists())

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

    def test_gpu_session_prefers_nvidia_icd_over_software_llvmpipe(self):
        icd_dir = self.directory / "icd.d"
        icd_dir.mkdir()
        nvidia_icd = icd_dir / "nvidia_icd.json"
        llvmpipe_icd = icd_dir / "lvp_icd.json"
        nvidia_icd.write_text('{"file_format_version": "1.0.0"}')
        llvmpipe_icd.write_text('{"file_format_version": "1.0.0"}')
        captured_icd = self.directory / "captured-icd"
        fake_gpu_host = self.directory / "fake-gpu-host"
        fake_gpu_host.write_text(
            '#!/bin/sh\n'
            f'printf "%s" "${{VK_ICD_FILENAMES:-}}" > "{captured_icd}"\n'
            'sock=""\n'
            'for arg in "$@"; do sock="$arg"; done\n'
            'touch "$sock"\n'
            'exec sleep 60\n'
        )
        fake_gpu_host.chmod(0o755)
        self.environment.pop("VK_ICD_FILENAMES", None)
        self.environment["IDROID_GPU_HOST"] = str(fake_gpu_host)
        self.environment["IDROID_VULKAN_ICD_DIRS"] = str(icd_dir)

        result = self.command(
            "session", "start", "--root", str(self.root), "--web-port", "0", "--gpu"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(captured_icd.read_text(), str(nvidia_icd))

    def test_gpu_session_falls_back_to_llvmpipe_when_no_hardware_icd_exists(self):
        icd_dir = self.directory / "icd-sw.d"
        icd_dir.mkdir()
        llvmpipe_icd = icd_dir / "lvp_icd.json"
        llvmpipe_icd.write_text('{"file_format_version": "1.0.0"}')
        captured_icd = self.directory / "captured-sw-icd"
        fake_gpu_host = self.directory / "fake-gpu-host-sw"
        fake_gpu_host.write_text(
            '#!/bin/sh\n'
            f'printf "%s" "${{VK_ICD_FILENAMES:-}}" > "{captured_icd}"\n'
            'sock=""\n'
            'for arg in "$@"; do sock="$arg"; done\n'
            'touch "$sock"\n'
            'exec sleep 60\n'
        )
        fake_gpu_host.chmod(0o755)
        self.environment.pop("VK_ICD_FILENAMES", None)
        self.environment["IDROID_GPU_HOST"] = str(fake_gpu_host)
        self.environment["IDROID_VULKAN_ICD_DIRS"] = str(icd_dir)

        result = self.command(
            "session", "start", "--root", str(self.root), "--web-port", "0", "--gpu"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(captured_icd.read_text(), str(llvmpipe_icd))

    def test_gpu_session_respects_explicit_vk_icd_filenames_override(self):
        captured_icd = self.directory / "captured-explicit-icd"
        fake_gpu_host = self.directory / "fake-gpu-host-explicit"
        fake_gpu_host.write_text(
            '#!/bin/sh\n'
            f'printf "%s" "${{VK_ICD_FILENAMES:-}}" > "{captured_icd}"\n'
            'sock=""\n'
            'for arg in "$@"; do sock="$arg"; done\n'
            'touch "$sock"\n'
            'exec sleep 60\n'
        )
        fake_gpu_host.chmod(0o755)
        self.environment["IDROID_GPU_HOST"] = str(fake_gpu_host)
        self.environment["VK_ICD_FILENAMES"] = "/custom/path/my_icd.json"

        result = self.command(
            "session", "start", "--root", str(self.root), "--web-port", "0", "--gpu"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(captured_icd.read_text(), "/custom/path/my_icd.json")

    def test_show_full_ui_opens_web_url_instead_of_invalid_panel_args(self):
        (self.state / "web.port").write_text("8080")
        fake_bin = self.directory / "bin"
        fake_bin.mkdir()
        opened_url = self.directory / "opened-url"
        xdg_open = fake_bin / "xdg-open"
        xdg_open.write_text(f'#!/bin/sh\nprintf "%s" "$1" > "{opened_url}"\n')
        xdg_open.chmod(0o755)
        self.environment["DISPLAY"] = ":0"
        self.environment["PATH"] = f"{fake_bin}:{self.environment.get('PATH', '')}"

        result = self.command("show-full-ui")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("http://127.0.0.1:8080", result.stdout)
        self.assertNotIn("Talks to ikernel's panel link", result.stdout)
        import time
        deadline = time.monotonic() + 1.0
        while not opened_url.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(opened_url.read_text(), "http://127.0.0.1:8080")

    def test_gpu_bundle_directory_is_forwarded_to_ikernel_without_modifying_root(self):
        bundle_dir = self.directory / "reims-graphics.bundle"
        bundle_dir.mkdir()
        (bundle_dir / "Info.plist").write_text("<plist/>")
        captured_args = self.directory / "captured-ikernel-args"
        self.translator.write_text(
            '#!/bin/sh\n'
            f'printf "%s\\n" "$@" > "{captured_args}"\n'
            'exec sleep 60\n'
        )
        self.environment["IDROID_GPU_BUNDLE"] = str(bundle_dir)

        result = self.command("session", "start", "--root", str(self.root), "--web-port", "0")
        self.assertEqual(result.returncode, 0, result.stderr)
        args_text = captured_args.read_text()
        self.assertIn("--gpu-bundle\n" + str(bundle_dir), args_text)
        self.assertFalse(
            (self.root / "System" / "Library" / "Extensions" / "reims-graphics.bundle").exists()
        )

    def test_session_forwards_hybrid_core_placement_flags_to_ikernel(self):
        captured_args = self.directory / "captured-core-args"
        self.translator.write_text(
            '#!/bin/sh\n'
            f'printf "%s\\n" "$@" > "{captured_args}"\n'
            'exec sleep 60\n'
        )

        result = self.command("session", "start", "--root", str(self.root), "--web-port", "0")
        self.assertEqual(result.returncode, 0, result.stderr)
        args = captured_args.read_text().splitlines()
        self.assertIn("--home-cores", args)
        self.assertIn("--p-cores", args)
        p_idx = args.index("--p-cores")
        self.assertIn("SpringBoard", args[p_idx + 1])
        self.assertIn("backboardd", args[p_idx + 1])
        self.assertIn("com.apple.WebKit.WebContent", args[p_idx + 1])
        self.assertIn("com.apple.WebKit.GPU", args[p_idx + 1])
        self.assertIn("com.apple.WebKit.Networking", args[p_idx + 1])
        self.assertIn("idroid-dns", args[p_idx + 1])
        self.assertIn("--e-cores", args)
        e_idx = args.index("--e-cores")
        self.assertIn("PhotosFileProvider", args[e_idx + 1])
        self.assertNotIn("chronod", args[e_idx + 1])
        self.assertIn("--p-cores-apps", args)
        self.assertNotIn("--e-cores-widgets", args)
        self.assertIn("--launch-readahead-ms", args)
        ra_idx = args.index("--launch-readahead-ms")
        self.assertEqual(args[ra_idx + 1], "15000")

    def test_gpu_host_respects_p_core_opt_out_env(self):
        fake_gpu_host = self.directory / "fake-gpu-host-affinity"
        fake_gpu_host.write_text(
            '#!/bin/sh\n'
            'sock=""\n'
            'for arg in "$@"; do sock="$arg"; done\n'
            'touch "$sock"\n'
            'exec sleep 60\n'
        )
        fake_gpu_host.chmod(0o755)
        self.environment["IDROID_GPU_HOST"] = str(fake_gpu_host)
        self.environment["IDROID_GPU_HOST_P_CORES"] = "0"

        result = self.command(
            "session", "start", "--root", str(self.root), "--web-port", "0", "--gpu"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("GPU-host P-cores:", self.command("status").stdout)

    def test_gpu_host_pins_to_detected_p_cores_on_hybrid_topology(self):
        allowed = sorted(os.sched_getaffinity(0))
        if len(allowed) < 3:
            self.skipTest("requires at least 3 allowed CPUs")
        fast_cpus = allowed[:2]
        slow_cpus = allowed[2:]
        cpufreq = self.directory / "cpufreq"
        cpufreq.mkdir()
        p0 = cpufreq / "policy0"
        p0.mkdir()
        (p0 / "cpuinfo_max_freq").write_text("4800000\n")
        (p0 / "related_cpus").write_text(",".join(str(c) for c in fast_cpus) + "\n")
        p1 = cpufreq / "policy1"
        p1.mkdir()
        (p1 / "cpuinfo_max_freq").write_text("3500000\n")
        (p1 / "related_cpus").write_text(",".join(str(c) for c in slow_cpus) + "\n")

        fake_gpu_host = self.directory / "fake-gpu-host-pinned"
        fake_gpu_host.write_text(
            '#!/bin/sh\n'
            'sock=""\n'
            'for arg in "$@"; do sock="$arg"; done\n'
            'touch "$sock"\n'
            'exec sleep 60\n'
        )
        fake_gpu_host.chmod(0o755)
        self.environment["IDROID_GPU_HOST"] = str(fake_gpu_host)
        self.environment["IDROID_CPUFREQ_ROOT"] = str(cpufreq)
        self.environment.pop("IDROID_GPU_HOST_P_CORES", None)

        result = self.command(
            "session", "start", "--root", str(self.root), "--web-port", "0", "--gpu"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        status_out = self.command("status").stdout
        self.assertIn("GPU-host P-cores:", status_out)
        import json
        state = json.loads((self.state / "session.json").read_text())
        gpu_pid = state["gpu-host"]["pid"]
        self.assertEqual(os.sched_getaffinity(gpu_pid), set(fast_cpus))

    def test_host_audio_bridge_forwards_audio_socket_and_respects_opt_out(self):
        fake_player = self.directory / "pw-play"
        fake_player.write_text("#!/bin/sh\nexec cat >/dev/null\n")
        fake_player.chmod(0o755)
        captured_args = self.directory / "captured-audio-args"
        self.translator.write_text(
            '#!/bin/sh\n'
            f'printf "%s\\n" "$@" > "{captured_args}"\n'
            'exec sleep 60\n'
        )
        self.environment["IDROID_AUDIO_PLAYER"] = str(fake_player)

        result = self.command("session", "start", "--root", str(self.root), "--web-port", "0")
        self.assertEqual(result.returncode, 0, result.stderr)
        args = captured_args.read_text().splitlines()
        self.assertIn("--audio-socket", args)
        self.assertIn("Audio:", self.command("status").stdout)
        self.assertEqual(self.command("session", "stop").returncode, 0)

        captured_args.unlink()
        result_no_audio = self.command(
            "session", "start", "--root", str(self.root), "--web-port", "0", "--no-host-audio"
        )
        self.assertEqual(result_no_audio.returncode, 0, result_no_audio.stderr)
        args_no_audio = captured_args.read_text().splitlines()
        self.assertNotIn("--audio-socket", args_no_audio)
        self.assertNotIn("Audio:", self.command("status").stdout)

    def test_session_run_forwards_ikernel_diag_args_and_rejects_invalid_flags(self):
        captured_args = self.directory / "captured-diag-args"
        self.translator.write_text(
            '#!/bin/sh\n'
            f'printf "%s\\n" "$@" > "{captured_args}"\n'
            'exit 0\n'
        )
        self.translator.chmod(0o755)
        self.environment.update(
            IDROID_SESSION_TRANSLATOR=str(self.translator),
            IDROID_SESSION_IKERNEL="/bin/true",
            IDROID_SESSION_HELPER="/bin/true",
            IDROID_SESSION_IKERNEL_DIAG_ARGS="--only asd --log missing,path,caller",
        )
        result = self.command(
            "_session-run", str(self.root), str(self.state), "0", "/sbin/launchd"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        args = captured_args.read_text().splitlines()
        idx = args.index("--only")
        self.assertEqual(args[idx : idx + 4], ["--only", "asd", "--log", "missing,path,caller"])

        self.environment["IDROID_SESSION_IKERNEL_DIAG_ARGS"] = "--gpu /tmp/sock"
        bad = self.command(
            "_session-run", str(self.root), str(self.state), "0", "/sbin/launchd"
        )
        self.assertEqual(bad.returncode, 2)


if __name__ == "__main__":
    unittest.main()
