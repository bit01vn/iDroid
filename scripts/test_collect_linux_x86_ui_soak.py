# SPDX-License-Identifier: GPL-3.0-or-later
"""Focused tests for bounded session-scoped UI soak observations."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts import collect_linux_x86_ui_soak as collector


class CollectorTest(unittest.TestCase):
    def test_collector_writes_only_new_frames_within_existing_byte_bound(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / 'metrics.jsonl'
            args = collector.parser().parse_args([
                '--state-dir', str(root), '--out', str(output), '--run-id', 'compact',
                '--panel-url', 'http://unused', '--arm', 'private',
                '--launch-monotonic-ns', '100', '--duration-s', '.13',
                '--interval-s', '.05', '--max-output-bytes', '16384'])
            frame = {'frame': 1, 'monotonic_ns': 110, 'encode_ms': 2}
            payload = {'stream_id': 'a', 'connection_generation': 1, 'connected': True,
                       'frames': 1, 'recent_frames': [frame] * 200}
            with patch.object(collector, 'fetch_metrics', return_value=payload), \
                 patch.object(collector, 'self_cgroup_snapshot', return_value={'status': 'unknown'}):
                summary = collector.collect(args)
            rows = [json.loads(line) for line in output.read_text().splitlines()]
            self.assertGreaterEqual(len(rows), 2)
            self.assertEqual(sum(len(row['panel']['recent_frames']) for row in rows), 1)
            self.assertTrue(all(row['panel']['recent_frames_compacted'] for row in rows))
            self.assertTrue(all(row['panel']['recent_frames_reported_count'] == 200 for row in rows))
            self.assertTrue(all(row['panel']['frames'] == 1 for row in rows))
            self.assertLess(output.stat().st_size, args.max_output_bytes)
            self.assertEqual(summary['frames']['fresh_frame_count'], 1)
            self.assertEqual(len(payload['recent_frames']), 200)
            self.assertFalse((root / 'metrics.boot90-profile.jsonl').exists())

    def test_boot90_profile_is_opt_in_bounded_and_uses_current_cgroup(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            proc, cgroup_root, _ = self.proc_fixture(root)
            cgroup = cgroup_root / 'test/session'
            (cgroup / 'memory.swap.current').write_text('7\n')
            (cgroup / 'cpu.pressure').write_text('some avg10=0 total=2\n')
            out = root / 'metrics.jsonl'
            args = collector.parser().parse_args([
                '--state-dir', str(root), '--out', str(out), '--run-id', 'profile',
                '--panel-url', 'http://unused', '--arm', 'private',
                '--launch-monotonic-ns', '100', '--duration-s', '.13',
                '--interval-s', '.05', '--max-output-bytes', '16384', '--boot90-profile',
                '--cgroup-root', str(cgroup_root)])
            args.profile_proc_root = proc
            payload = {'connected': False, 'frames': 0, 'recent_frames': []}
            (root / 'session.json').write_text(json.dumps({
                'gpu-host': {'pid': 123, 'start': 'boot-test:77'}}))
            with patch.object(collector, 'fetch_metrics', return_value=payload), \
                 patch.object(collector, 'self_cgroup_snapshot', return_value={'status': 'unknown'}), \
                 patch.object(collector.Boot90Sampler, 'register_exec', autospec=True,
                              return_value=True) as register_exec:
                summary = collector.collect(args)
            profile_path = root / 'metrics.boot90-profile.jsonl'
            rows = [json.loads(line) for line in profile_path.read_text().splitlines()]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['cgroup']['memory_swap_current_bytes'], 7)
            self.assertIn('cpu_pressure', rows[0]['cgroup'])
            self.assertEqual(summary['boot90_profile']['sample_interval_s'], 1.0)
            self.assertEqual(summary['boot90_profile']['max_bytes'], 16 * 1024 * 1024)
            self.assertEqual(collector.sampler_cgroup_dir(proc, cgroup_root), cgroup.resolve())
            register_exec.assert_any_call(unittest.mock.ANY, 'gpu-host', 123,
                                          expected_identity='boot-test:77')

    def test_profile_interval_bounds_and_forwarding(self):
        required = ['--state-dir', '/tmp', '--out', '/tmp/unused', '--run-id', 'test',
                    '--panel-url', 'http://unused', '--arm', 'private', '--launch-monotonic-ns', '100']
        for value in ('0.9', '10.1', 'nan'):
            with self.assertRaises(SystemExit):
                collector.main(required + ['--boot90-profile-interval-s', value])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            proc, cgroup_root, _ = self.proc_fixture(root)
            args = collector.parser().parse_args([
                '--state-dir', str(root), '--out', str(root / 'metrics.jsonl'), '--run-id', 'profile',
                '--panel-url', 'http://unused', '--arm', 'private', '--launch-monotonic-ns', '100',
                '--duration-s', '.01', '--interval-s', '.01', '--boot90-profile',
                '--boot90-profile-interval-s', '2', '--cgroup-root', str(cgroup_root)])
            args.profile_proc_root = proc
            with patch.object(collector, 'fetch_metrics', return_value={}), \
                 patch.object(collector, 'self_cgroup_snapshot', return_value={'status': 'unknown'}), \
                 patch.object(collector, 'Boot90Sampler', wraps=collector.Boot90Sampler) as sampler:
                summary = collector.collect(args)
            self.assertEqual(sampler.call_args.kwargs['interval_s'], 2)
            self.assertEqual(summary['boot90_profile']['sample_interval_s'], 2)

    def test_existing_metrics_output_does_not_leave_profile_sidecar(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            proc, cgroup_root, _ = self.proc_fixture(root)
            output = root / 'metrics.jsonl'
            output.write_text('existing output\n')
            args = collector.parser().parse_args([
                '--state-dir', str(root), '--out', str(output), '--run-id', 'existing',
                '--panel-url', 'http://unused', '--arm', 'private',
                '--launch-monotonic-ns', '100', '--duration-s', '.1',
                '--boot90-profile', '--cgroup-root', str(cgroup_root)])
            args.profile_proc_root = proc
            profile_path = root / 'metrics.boot90-profile.jsonl'
            with patch.object(collector, 'Boot90Sampler') as sampler_cls:
                with self.assertRaises(FileExistsError):
                    collector.collect(args)
            sampler_cls.assert_not_called()
            self.assertEqual(output.read_text(), 'existing output\n')
            self.assertFalse(profile_path.exists())

    def test_sampler_cgroup_path_rejects_mount_escape(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            proc = root / 'proc'
            (proc / 'self').mkdir(parents=True)
            (proc / 'self/cgroup').write_text('0::/../../outside\n')
            with self.assertRaisesRegex(ValueError, 'escapes'):
                collector.sampler_cgroup_dir(proc, root / 'cgroup')

    def test_frame_records_are_compacted_without_losing_reconnect_or_summary(self):
        tracker = collector.FrameTracker(100)
        frame = {"frame": 1, "monotonic_ns": 110, "encode_ms": 2}
        payload = {"stream_id": "a", "connection_generation": 1, "recent_frames": [frame]}
        self.assertEqual(tracker.observe(payload, 120), [frame])
        for _ in range(100):
            self.assertEqual(tracker.observe(payload, 130), [])
        self.assertEqual(tracker.fresh_frames, 1)
        self.assertEqual(tracker.encode_ms, [2])
        payload['connection_generation'] = 2
        self.assertEqual(tracker.observe(payload, 140), [frame])
        self.assertEqual(tracker.fresh_frames, 2)
        self.assertEqual(tracker.encode_ms, [2, 2])

    def proc_fixture(self, root: Path, *, start=77):
        proc = root / "proc"
        pid = proc / "123"
        (proc / "sys/kernel/random").mkdir(parents=True)
        (proc / "sys/kernel/random/boot_id").write_text("boot-test\n")
        (proc / "self").mkdir()
        (proc / "self/cgroup").write_text("0::/test/session\n")
        pid.mkdir()
        fields = ["0"] * 20
        fields[0] = "S"
        fields[11], fields[12], fields[19] = "20", "10", str(start)
        (pid / "stat").write_text("123 (fixture process) " + " ".join(fields))
        (pid / "status").write_text("Name:\tfixture\nThreads:\t3\n")
        (pid / "io").write_text("read_bytes: 100\nwrite_bytes: 200\nrchar: 300\n")
        (pid / "smaps_rollup").write_text("Pss: 42 kB\n")
        (pid / "fd").mkdir()
        (pid / "fd/0").symlink_to("/dev/null")
        (pid / "fd/1").symlink_to("/dev/null")
        (pid / "exe").symlink_to("/bin/fixture")
        (pid / "cgroup").write_text("0::/test/session\n")
        cg = root / "cgroup/test/session"
        cg.mkdir(parents=True)
        (cg / "cpu.stat").write_text("usage_usec 100\nthrottled_usec 7\nnr_throttled 2\n")
        (cg / "io.stat").write_text("8:0 rbytes=1 wbytes=2\n")
        (cg / "memory.current").write_text("4096\n")
        (cg / "memory.peak").write_text("8192\n")
        (cg / "memory.events").write_text("oom 0\noom_kill 0\n")
        (cg / "pids.current").write_text("4\n")
        return proc, root / "cgroup", {"pid": 123, "start": f"boot-test:{start}"}

    def test_process_capture_is_session_identity_scoped(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            proc, cg, record = self.proc_fixture(root)
            sample = collector.capture_process("ikernel", record, proc_root=proc,
                                               cgroup_root=cg, ticks_per_second=10)
            self.assertEqual(sample["identity_status"], "verified")
            self.assertEqual(sample["cpu_seconds"], 3.0)
            self.assertEqual(sample["read_write_bytes"], {"read_bytes": 100, "write_bytes": 200,
                                                           "rchar": 300})
            self.assertEqual(sample["pss_kib"], 42)
            self.assertEqual(sample["fd_count"], 2)
            self.assertEqual(sample["thread_count"], 3)
            self.assertEqual(sample["cgroup"]["memory_current_bytes"], 4096)
            group = collector.self_cgroup_snapshot(proc_root=proc, cgroup_root=cg)
            self.assertEqual(group["cpu_usage_usec"], 100)
            self.assertEqual(group["memory_peak_bytes"], 8192)
            self.assertEqual(group["read_bytes"], 1)
            stale = collector.capture_process("ikernel", {**record, "start": "boot-test:76"},
                                              proc_root=proc, cgroup_root=cg)
            self.assertEqual(stale["identity_status"], "unknown")
            self.assertIn("identity changed", stale["reason"])

    def test_frame_tracker_deduplicates_overlap_and_marks_only_observed_sequence_gaps(self):
        start = 1_000_000_000
        tracker = collector.FrameTracker(start)
        metrics = {"stream_id": "s", "connection_generation": 4, "recent_frames": [
            {"frame": 8, "monotonic_ns": start - 1, "recv_ms": 2},
            {"frame": 1, "monotonic_ns": start + 10, "recv_ms": 1, "encode_ms": 3,
             "queue_ms": 4},
            {"frame": 2, "monotonic_ns": start + 30, "recv_ms": 1, "encode_ms": 3,
             "queue_ms": 4},
        ]}
        tracker.observe(metrics, start + 40)
        tracker.observe(metrics, start + 50)
        metrics["recent_frames"] = [
            {"frame": 5, "monotonic_ns": start + 70, "recv_ms": 1},
        ]
        tracker.observe(metrics, start + 80)
        summary = tracker.summary()
        self.assertEqual(summary["fresh_frame_count"], 3)
        self.assertEqual(summary["old_history_count"], 1)
        self.assertEqual(summary["unobserved_publication_sequence_count"], 2)
        self.assertEqual(summary["last_sequence"], 5)
        self.assertIsInstance(summary["home_verified"], dict)
        self.assertEqual(summary["frame_interval_ms"]["count"], 2)

    def test_missing_io_controller_retains_cpu_and_memory(self):
        with tempfile.TemporaryDirectory() as temp:
            proc, cg, _ = self.proc_fixture(Path(temp))
            (proc / 'self').mkdir(exist_ok=True)
            (proc / 'self/cgroup').write_text('0::/test/session\n')
            (cg / 'test/session/io.stat').unlink()
            sample = collector.self_cgroup_snapshot(proc, cg)
            self.assertEqual(sample['status'], 'observed')
            self.assertEqual(sample['cpu_usage_usec'], 100)
            self.assertEqual(sample['memory_current_bytes'], 4096)
            self.assertIn('unknown', sample['read_bytes'])

    def test_store_comparison_uses_device_inode_not_growth(self):
        self.assertTrue(collector.same_store_object(
            {"status": "observed", "device": 1, "inode": 2, "size_bytes": 10},
            {"status": "observed", "device": 1, "inode": 2, "size_bytes": 20}))
        self.assertFalse(collector.same_store_object(
            {"status": "observed", "device": 1, "inode": 2},
            {"status": "observed", "device": 1, "inode": 3}))
        self.assertIsNone(collector.same_store_object({"status": "unknown"}, {"status": "observed"}))

    def test_whole_run_cgroup_delta_uses_same_path_and_keeps_scope_label(self):
        first = {"status": "observed", "path": "/slice/run", "cpu_usage_usec": 100,
                 "cpu_throttled_usec": 10, "cpu_nr_throttled": 1,
                 "read_bytes": 1_000, "write_bytes": 2_000,
                 "memory_events": {"oom": 0, "oom_kill": 0}}
        last = {"status": "observed", "path": "/slice/run", "cpu_usage_usec": 900,
                "cpu_throttled_usec": 90, "cpu_nr_throttled": 5,
                "read_bytes": 1_600, "write_bytes": 2_900,
                "memory_peak_bytes": 8192, "memory_events": {"oom": 1, "oom_kill": 0}}
        window = collector.cgroup_window_delta(
            first, last, {"memory_current_bytes": 4096, "pids_current": 7})
        self.assertEqual(window["counters"], {"cpu_usage_usec": 800, "cpu_throttled_usec": 80,
                                               "cpu_nr_throttled": 4, "read_bytes": 600,
                                               "write_bytes": 900})
        self.assertEqual(window["memory_events_delta"], {"oom": 1, "oom_kill": 0})
        self.assertEqual(window["memory_peak_bytes_at_end"], 8192)
        self.assertEqual(window["memory_current_sampled_peak_bytes"], 4096)
        self.assertIn("dedication is not verified", window["scope"])
        changed = collector.cgroup_window_delta(first, {**last, "path": "/other"})
        self.assertEqual(changed["status"], "unknown")

    def test_sigterm_flushes_jsonl_and_final_writer_counters(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state, out = root / "state", root / "metrics.jsonl"
            state.mkdir()
            store = state / "shared_core.tb"
            store.write_bytes(b"store")
            session = {"ikernel": {"pid": 999999, "start": "no-such"},
                       "shared_tb_store": str(store),
                       "shared_tb_async_writer": {"pid": 999998, "start": "writer-id"}}
            (state / "session.json").write_text(json.dumps(session))
            (state / "shared-tb-writer.log").write_text("ready\n")
            launch = time.monotonic_ns()
            process = subprocess.Popen([
                sys.executable, "scripts/collect_linux_x86_ui_soak.py", "--state-dir", str(state),
                "--panel-url", "http://127.0.0.1:1", "--run-id", "test", "--arm", "async-cold",
                "--launch-monotonic-ns", str(launch), "--duration-s", "10", "--interval-s", ".1",
                "--out", str(out),
            ], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and (not out.exists() or out.stat().st_size == 0):
                time.sleep(.02)
            self.assertTrue(out.exists() and out.stat().st_size > 0)
            (state / "shared-tb-writer.log").write_text(
                "ready\nreceived=9 stored=8 rejected=1 errors=0 loss_possible=1\n")
            os.kill(process.pid, signal.SIGTERM)
            _, stderr = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, stderr.decode())
            summary = json.loads(Path(str(out) + ".summary.json").read_text())
            self.assertGreaterEqual(summary["sample_count"], 1)
            self.assertEqual(summary["writer"]["received"], 9)
            self.assertTrue(summary["writer"]["loss_possible"])
            self.assertEqual(summary["frames"]["home_verified"]["unknown"],
                             "visual verification was not supplied to collector")

    def test_boot_metrics_default_off_and_single_static_frame(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            out_off = root / "off.jsonl"
            args_off = collector.parser().parse_args([
                "--state-dir", str(root), "--out", str(out_off), "--run-id", "off",
                "--panel-url", "http://unused", "--arm", "private",
                "--launch-monotonic-ns", "1000", "--duration-s", ".12", "--interval-s", ".05",
            ])
            self.assertFalse(args_off.boot_metrics)
            frame = {"frame": 1, "monotonic_ns": 2_000_000_000, "encode_ms": 2}
            payload = {"stream_id": "s1", "connection_generation": 1, "connected": True,
                       "frames": 1, "recent_frames": [frame]}
            with patch.object(collector, "fetch_metrics", return_value=payload), \
                 patch.object(collector, "self_cgroup_snapshot", return_value={"status": "unknown"}):
                summary_off = collector.collect(args_off)
            self.assertNotIn("boot_milestones", summary_off)

            out_on = root / "on.jsonl"
            args_on = collector.parser().parse_args([
                "--state-dir", str(root), "--out", str(out_on), "--run-id", "on",
                "--panel-url", "http://unused", "--arm", "private",
                "--launch-monotonic-ns", "1000", "--duration-s", ".12", "--interval-s", ".05",
                "--boot-metrics",
            ])
            self.assertTrue(args_on.boot_metrics)
            with patch.object(collector, "fetch_metrics", return_value=payload), \
                 patch.object(collector, "self_cgroup_snapshot", return_value={"status": "unknown"}):
                summary_on = collector.collect(args_on)
            milestones = summary_on["boot_milestones"]
            self.assertEqual(milestones["t0_ns"], 1000)
            self.assertEqual(milestones["frame_1"]["status"], "observed")
            self.assertEqual(milestones["frame_1"]["monotonic_ns"], 2_000_000_000)
            self.assertEqual(milestones["frame_1"]["source"], "panel_metrics")
            self.assertFalse(milestones["frame_1"]["sampled"])
            self.assertEqual(milestones["frame_2"]["status"], "unknown")
            self.assertEqual(milestones["first_connected"]["status"], "observed")
            self.assertTrue(milestones["first_connected"]["sampled"])
            self.assertEqual(milestones["first_connected"]["resolution_s"], 0.05)

    def test_boot_metrics_reconnect_tracks_first_two_fresh_frames(self):
        tracker = collector.FrameTracker(1_000)
        f1 = {"frame": 1, "monotonic_ns": 2_000, "encode_ms": 1}
        f2 = {"frame": 1, "monotonic_ns": 5_000, "encode_ms": 1}
        tracker.observe({"stream_id": "s1", "connection_generation": 1, "recent_frames": [f1]}, 2_500)
        tracker.observe({"stream_id": "s1", "connection_generation": 2, "recent_frames": [f2]}, 5_500)
        with tempfile.TemporaryDirectory() as temp:
            milestones = collector.build_boot_milestones(
                t0_ns=1_000, state_dir=Path(temp), session={}, tracker=tracker,
                first_connected_window=None, interval_s=0.5,
            )
        self.assertEqual(milestones["frame_1"]["monotonic_ns"], 2_000)
        self.assertEqual(milestones["frame_2"]["monotonic_ns"], 5_000)

    def test_inherited_warm_counters_use_phase_delta_not_raw(self):
        first = {"status": "observed", "path": "/slice/warm", "cpu_usage_usec": 500_000,
                 "cpu_throttled_usec": 100, "cpu_nr_throttled": 2,
                 "read_bytes": 10_000, "write_bytes": 20_000,
                 "memory_events": {"oom": 0, "oom_kill": 0}}
        last = {"status": "observed", "path": "/slice/warm", "cpu_usage_usec": 650_000,
                "cpu_throttled_usec": 125, "cpu_nr_throttled": 3,
                "read_bytes": 12_500, "write_bytes": 21_000,
                "memory_events": {"oom": 0, "oom_kill": 0}}
        delta = collector.cgroup_window_delta(first, last)
        self.assertEqual(delta["counters"]["cpu_usage_usec"], 150_000)
        self.assertEqual(delta["counters"]["read_bytes"], 2_500)
        self.assertEqual(delta["counters"]["write_bytes"], 1_000)

    def test_missing_events_marked_unknown_and_gpu_cpu_not_treated_as_submit(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp)
            (state / "gpu-host.log").write_text(
                "gpu-host: the CPU placement: the P set is 12 of the 12 CPUs\n"
                "reims-vgpu: passes over 60.0 s: 0 passes, GPU 0.0 ms\n"
            )
            (state / "ikernel.log").write_text(
                "timeline: memory ns=5000 uptime_ns=0\n"
                "timeline: spawn_backboardd pid=12 ns=6000\n"
            )
            milestones = collector.build_boot_milestones(
                t0_ns=1_000, state_dir=state, session={},
                tracker=collector.FrameTracker(1_000),
                first_connected_window=None, interval_s=1.0,
            )
            self.assertEqual(milestones["first_gpu_submit"]["status"], "unknown")
            self.assertEqual(milestones["spawn_backboardd"]["status"], "observed")
            self.assertEqual(milestones["spawn_backboardd"]["monotonic_ns"], 6000)
            self.assertEqual(milestones["spawn_backboardd"]["source"], "ikernel_log")
            for missing in ("session_start", "exec_launchd", "exit_backboardd",
                            "spawn_SpringBoard", "exit_SpringBoard", "first_connected",
                            "frame_1", "frame_2", "home_a", "input", "home_b_response"):
                self.assertEqual(milestones[missing]["status"], "unknown", missing)

    def test_boot_target_boundary_classification(self):
        self.assertEqual(collector.classify_boot_target(29.99), "pass")
        self.assertEqual(collector.classify_boot_target(30.01), "fail")

    def test_build_boot_milestones_parses_ikernel_entry_and_fsck(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp)
            (state / "ikernel.log").write_text(
                "timeline: ikernel_entry ns=2000\n"
                "timeline: fsck_start ns=3000\n"
                "timeline: fsck_end ns=4500\n"
            )
            milestones = collector.build_boot_milestones(
                t0_ns=1_000, state_dir=state, session={},
                tracker=collector.FrameTracker(1_000),
                first_connected_window=None, interval_s=1.0,
            )
            self.assertEqual(milestones["ikernel_entry"]["status"], "observed")
            self.assertEqual(milestones["ikernel_entry"]["monotonic_ns"], 2000)
            self.assertEqual(milestones["fsck_start"]["status"], "observed")
            self.assertEqual(milestones["fsck_start"]["monotonic_ns"], 3000)
            self.assertEqual(milestones["fsck_end"]["status"], "observed")
            self.assertEqual(milestones["fsck_end"]["monotonic_ns"], 4500)


if __name__ == "__main__":
    unittest.main()
