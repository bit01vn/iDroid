# SPDX-License-Identifier: GPL-3.0-or-later
"""Fake procfs/cgroup tests for the boot90 sampler."""
import json
from pathlib import Path
import tempfile
import unittest

import boot90_sampler as sampler


def proc_stat(pid, *, ticks=100, start=77, cpu=2, nice=0, state="S", minflt=10, majflt=2):
    # After comm, proc stat fields 3..39; target fields are state, minflt, majflt,
    # utime, stime, nice, starttime and processor.
    fields = [state] + ["0"] * 36
    fields[7] = str(minflt)
    fields[9] = str(majflt)
    fields[11] = str(ticks // 2)
    fields[12] = str(ticks - ticks // 2)
    fields[16] = str(nice)
    fields[19] = str(start)
    fields[36] = str(cpu)
    return f"{pid} (name with ) paren) " + " ".join(fields) + "\n"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class FakeTree:
    def __init__(self, root):
        self.root = Path(root)
        self.proc = self.root / "proc"
        self.cgroup = self.root / "cgroup"
        self.pid = 321
        self.tid = 322
        self.start = 88
        self.ticks = 100
        self.minflt = 10
        self.majflt = 2
        self.vol_ctxt = 40
        self.nonvol_ctxt = 5
        self.include_ctxt = True
        write(self.proc / "sys/kernel/random/boot_id", "boot-test\n")
        self.runtime = 1_000_000
        self.wait = 2_000_000
        self.make_proc()
        self.make_cgroup()

    def make_proc(self):
        base = self.proc / str(self.pid)
        write(base / "stat", proc_stat(self.pid, start=self.start))
        (base / "cmdline").parent.mkdir(parents=True, exist_ok=True)
        (base / "cmdline").write_bytes(b"/System/Library/CoreServices/SpringBoard\0")
        write(base / "comm", "SpringBoard\n")
        write(base / "task" / str(self.tid) / "stat",
              proc_stat(self.tid, ticks=self.ticks, start=self.start, nice=3, cpu=5,
                        minflt=self.minflt, majflt=self.majflt))
        write(base / "task" / str(self.tid) / "schedstat",
              f"{self.runtime} {self.wait} 9\n")
        status_text = "Name:\tSpringBoard\nCpus_allowed_list:\t0-3\n"
        if self.include_ctxt:
            status_text += (f"voluntary_ctxt_switches:\t{self.vol_ctxt}\n"
                            f"nonvoluntary_ctxt_switches:\t{self.nonvol_ctxt}\n")
        write(base / "task" / str(self.tid) / "status", status_text)
        write(base / "task" / str(self.tid) / "wchan", "futex_wait_queue\n")

    def make_cgroup(self):
        write(self.cgroup / "cpu.stat", "usage_usec 123\nthrottled_usec 8\n")
        write(self.cgroup / "memory.events", "max 1\noom 0\n")
        write(self.cgroup / "memory.stat", "anon 8192\nfile 1024\nshmem 512\nslab 64\nunknown_future_counter 999\n")
        write(self.cgroup / "memory.pressure", "some avg10=0.25 total=45\nfull avg10=0.01 total=3\n")
        write(self.cgroup / "memory.current", "4096\n")
        write(self.cgroup / "memory.swap.current", "0\n")
        write(self.cgroup / "cpu.pressure", "some avg10=0.00 avg60=0.00 avg300=0.00 total=12\n")

    def advance(self, *, ticks=160, runtime=6_000_000, wait=5_500_000,
                minflt=25, majflt=5, vol_ctxt=55, nonvol_ctxt=9):
        self.ticks, self.runtime, self.wait = ticks, runtime, wait
        self.minflt, self.majflt = minflt, majflt
        self.vol_ctxt, self.nonvol_ctxt = vol_ctxt, nonvol_ctxt
        self.make_proc()


class Boot90SamplerTests(unittest.TestCase):
    def test_discovers_cmdline_and_records_thread_deltas_and_cgroup(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            out = Path(tmp) / "samples.jsonl"
            ticks = iter((1_000_000_000, 2_000_000_000))
            sample = sampler.Boot90Sampler(out, tree.cgroup, proc_root=tree.proc,
                                           ticks_per_second=100, clock=lambda: next(ticks))
            self.assertTrue(sample.sample())
            tree.advance()
            self.assertTrue(sample.sample())
            sample.close()
            lines = [json.loads(x) for x in out.read_text().splitlines()]
            baseline = lines[0]["processes"]["SpringBoard"]["threads"][0]
            self.assertIsNone(baseline["minflt_delta"])
            self.assertIsNone(baseline["majflt_delta"])
            self.assertIsNone(baseline["voluntary_ctxt_switches_delta"])
            self.assertIsNone(baseline["nonvoluntary_ctxt_switches_delta"])
            thread = lines[1]["processes"]["SpringBoard"]["threads"][0]
            self.assertEqual(thread["cpu_seconds_delta"], 0.6)
            self.assertEqual(thread["sched_runtime_ns_delta"], 5_000_000)
            self.assertEqual(thread["runqueue_wait_ns_delta"], 3_500_000)
            self.assertEqual(thread["minflt_delta"], 15)
            self.assertEqual(thread["majflt_delta"], 3)
            self.assertEqual(thread["voluntary_ctxt_switches_delta"], 15)
            self.assertEqual(thread["nonvoluntary_ctxt_switches_delta"], 4)
            self.assertEqual(thread["nice"], 3)
            self.assertEqual(thread["cpu"], 5)
            self.assertEqual(thread["cpus_allowed_list"], "0-3")
            self.assertEqual(thread["state"], "S")
            self.assertEqual(thread["wchan"], "futex_wait_queue")
            self.assertEqual(thread["wchan_status"], "observed")
            self.assertEqual(lines[1]["cgroup"]["memory_current_bytes"], 4096)
            self.assertEqual(lines[1]["cgroup"]["memory_events"]["oom"], 0)
            self.assertEqual(lines[1]["cgroup"]["cpu_stat"]["throttled_usec"], 8)
            self.assertEqual(lines[1]["cgroup"]["memory_stat_bytes"],
                             {"anon": 8192, "file": 1024, "shmem": 512, "slab": 64})
            self.assertEqual(lines[1]["cgroup"]["memory_pressure"],
                             "some avg10=0.25 total=45\nfull avg10=0.01 total=3")

    def test_wchan_permission_error_is_marked_unavailable_without_dropping_thread(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            out = Path(tmp) / "samples.jsonl"
            sample = sampler.Boot90Sampler(out, tree.cgroup, proc_root=tree.proc)
            self.assertTrue(sample.register_exec("SpringBoard", tree.pid))
            original_read = sampler._read
            def deny_wchan(path):
                if Path(path).name == "wchan":
                    raise PermissionError("not readable")
                return original_read(path)
            with patch.object(sampler, "_read", side_effect=deny_wchan):
                self.assertTrue(sample.sample())
            sample.close()
            row = json.loads(out.read_text().splitlines()[0])
            thread = row["processes"]["SpringBoard"]["threads"][0]
            self.assertEqual(thread["state"], "S")
            self.assertIsNone(thread["wchan"])
            self.assertEqual(thread["wchan_status"], "unavailable")

    def test_exec_registration_checks_cmdline_and_starttime(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            out = Path(tmp) / "samples.jsonl"
            sample = sampler.Boot90Sampler(out, tree.cgroup, proc_root=tree.proc)
            self.assertTrue(sample.register_exec("SpringBoard", tree.pid))
            self.assertFalse(sample.register_exec("asd", tree.pid))
            self.assertEqual(sample.targets["SpringBoard"]["source"], "exec_record+cmdline/comm")
            sample.close()

    def test_role_matching_ignores_option_values_after_executable(self):
        argv = ["/usr/bin/python3", "scripts/validate_async_ui.py", "--gpu-host",
                "/home/user/build/gpu-host"]
        self.assertIsNone(sampler._role(argv))
        self.assertEqual(sampler._role(["/usr/bin/gpu-host", "--worker"]), "gpu-host")
        self.assertEqual(sampler._role(["/usr/bin/python3", "/opt/tools/gpu-host"]), "gpu-host")

    def test_session_registration_requires_matching_boot_id_and_starttime(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            out = Path(tmp) / "samples.jsonl"
            sample = sampler.Boot90Sampler(out, tree.cgroup, proc_root=tree.proc)
            self.assertTrue(sample.register_exec("gpu-host", tree.pid,
                                                 expected_identity="boot-test:88"))
            self.assertEqual(sample.targets["gpu-host"]["source"], "session+identity")
            self.assertFalse(sample.register_exec("gpu-host", tree.pid,
                                                  expected_identity="boot-test:87"))
            sample.close()

    def test_guest_comm_maps_when_host_cmdline_is_only_the_ikernel_launcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            (tree.proc / str(tree.pid) / "cmdline").write_bytes(b"/opt/idroid/ikernel\0")
            out = Path(tmp) / "samples.jsonl"
            sample = sampler.Boot90Sampler(out, tree.cgroup, proc_root=tree.proc)
            self.assertTrue(sample.register_exec("SpringBoard", tree.pid))
            self.assertEqual(sample.targets["SpringBoard"]["source"], "exec_record+cmdline/comm")
            sample.close()

    def test_pid_reuse_drops_stale_mapping_and_marks_missing_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            out = Path(tmp) / "samples.jsonl"
            sample = sampler.Boot90Sampler(out, tree.cgroup, proc_root=tree.proc)
            sample.register_exec("SpringBoard", tree.pid)
            sample.sample()
            tree.start += 1
            tree.make_proc()
            sample.sample()
            sample.close()
            rows = [json.loads(x) for x in out.read_text().splitlines()]
            self.assertEqual(rows[1]["processes"]["SpringBoard"]["status"], "identity_changed")
            self.assertEqual(sample.missing_process["SpringBoard"], 1)

    def test_process_exit_between_discovery_and_sample_is_recorded_as_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            out = Path(tmp) / "samples.jsonl"
            sample = sampler.Boot90Sampler(out, tree.cgroup, proc_root=tree.proc)
            self.assertTrue(sample.register_exec("SpringBoard", tree.pid))
            (tree.proc / str(tree.pid) / "stat").unlink()
            self.assertTrue(sample.sample())
            sample.close()
            row = json.loads(out.read_text().splitlines()[0])
            self.assertEqual(row["processes"]["SpringBoard"]["status"], "identity_changed")
            self.assertEqual(row["missing_process_samples"]["SpringBoard"], 1)

    def test_exited_thread_is_omitted_and_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            out = Path(tmp) / "samples.jsonl"
            sample = sampler.Boot90Sampler(out, tree.cgroup, proc_root=tree.proc)
            sample.register_exec("SpringBoard", tree.pid)
            sample.sample()
            (tree.proc / str(tree.pid) / "task" / str(tree.tid)).rename(
                tree.proc / str(tree.pid) / "task" / "gone")
            sample.sample()
            sample.sample()
            sample.close()
            rows = [json.loads(line) for line in out.read_text().splitlines()]
            row = rows[1]
            self.assertEqual(row["processes"]["SpringBoard"]["threads"], [])
            self.assertEqual(row["processes"]["SpringBoard"]["missing_thread_samples"], 1)
            self.assertEqual(rows[2]["processes"]["SpringBoard"]["missing_thread_samples"], 1)

    def test_missing_status_ctxt_switches_emit_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            tree.include_ctxt = False
            tree.make_proc()
            out = Path(tmp) / "samples.jsonl"
            ticks = iter((1_000_000_000, 2_000_000_000))
            sample = sampler.Boot90Sampler(out, tree.cgroup, proc_root=tree.proc,
                                           ticks_per_second=100, clock=lambda: next(ticks))
            self.assertTrue(sample.sample())
            tree.advance(minflt=17, majflt=4)
            self.assertTrue(sample.sample())
            sample.close()
            lines = [json.loads(x) for x in out.read_text().splitlines()]
            thread = lines[1]["processes"]["SpringBoard"]["threads"][0]
            self.assertEqual(thread["minflt_delta"], 7)
            self.assertEqual(thread["majflt_delta"], 2)
            self.assertIsNone(thread["voluntary_ctxt_switches_delta"])
            self.assertIsNone(thread["nonvoluntary_ctxt_switches_delta"])

    def test_output_bound_stops_before_writing_over_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = FakeTree(tmp)
            out = Path(tmp) / "samples.jsonl"
            sample = sampler.Boot90Sampler(out, tree.cgroup, proc_root=tree.proc, max_bytes=1)
            self.assertFalse(sample.sample())
            self.assertTrue(sample.stopped)
            self.assertEqual(out.stat().st_size, 0)
            self.assertFalse(sample.sample())


if __name__ == "__main__":
    unittest.main()
