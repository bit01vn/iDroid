# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded procfs/cgroup sampler for Linux x86 boot90 profiling.

Integration: create Boot90Sampler(output_path, cgroup_dir), call register_exec(role,
PID) when the namespace exec log identifies a target, and call sample() once per
second. Targets can also be discovered from cmdline or Linux comm. close() is
idempotent; sample() returns False once the 16 MiB output bound is reached.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import time

ROLES = ("SpringBoard", "backboardd", "asd", "gpu-host")
MAX_BYTES = 16 * 1024 * 1024
MEMORY_STAT_KEYS = frozenset(("anon", "file", "shmem", "kernel", "kernel_stack",
                              "pagetables", "slab", "slab_reclaimable",
                              "slab_unreclaimable", "active_anon", "inactive_anon",
                              "active_file", "inactive_file", "file_mapped", "file_dirty",
                              "file_writeback", "swapcached", "anon_thp", "file_thp",
                              "shmem_thp", "unevictable"))


def _read(path: Path):
    return path.read_text()


def _stat(path: Path) -> dict:
    """Parse proc stat despite spaces and ')' characters in comm."""
    text = _read(path).strip()
    close = text.rfind(")")
    if close < 0:
        raise ValueError("malformed proc stat")
    fields = text[close + 1:].split()  # field 3 starts at index 0
    if len(fields) < 37:
        raise ValueError("short proc stat")
    return {"state": fields[0], "minflt": int(fields[7]), "majflt": int(fields[9]),
            "utime": int(fields[11]), "stime": int(fields[12]),
            "nice": int(fields[16]), "starttime": int(fields[19]), "cpu": int(fields[36])}


def _cmdline(path: Path) -> list[str]:
    return [os.fsdecode(item) for item in path.read_bytes().split(b"\0") if item]


def _role(argv: list[str]) -> str | None:
    """Identify the executable, never an unrelated option value later in argv."""
    if not argv:
        return None
    names = [Path(argv[0]).name]
    # Script-backed roles use argv[1] as their script path. Keep this whitelist
    # narrow so a runner argument such as `--gpu-host /path/gpu-host` cannot match.
    if names[0] in {"python", "python3", "python3.12", "sh", "bash"} and len(argv) > 1:
        names.append(Path(argv[1]).name)
    for role in ROLES:
        if role in names:
            return role
    return None


def _key_values(path: Path) -> dict:
    values = {}
    for line in _read(path).splitlines():
        parts = line.split()
        if len(parts) == 2:
            try:
                values[parts[0]] = int(parts[1])
            except ValueError:
                continue
    return values


class Boot90Sampler:
    def __init__(self, output_path: Path, cgroup_dir: Path, *, proc_root=Path("/proc"),
                 interval_s=1.0, max_bytes=MAX_BYTES, clock=time.monotonic_ns,
                 ticks_per_second=None, discovery_interval_s=5.0):
        if interval_s <= 0 or max_bytes <= 0 or discovery_interval_s <= 0:
            raise ValueError("interval and max_bytes must be positive")
        self.output_path = Path(output_path)
        self.cgroup_dir = Path(cgroup_dir)
        self.proc_root = Path(proc_root)
        self.interval_s = interval_s
        self.discovery_interval_ns = int(discovery_interval_s * 1e9)
        self._last_discovery_ns = None
        self.max_bytes = max_bytes
        self.clock = clock
        self.ticks = ticks_per_second or os.sysconf("SC_CLK_TCK")
        self.targets: dict[str, dict] = {}
        self.previous: dict[tuple[str, int, int, int, int], tuple[int, int, int, int, int, int | None, int | None]] = {}
        self.missing: dict[str, int] = {role: 0 for role in ROLES}
        self.missing_process: dict[str, int] = {role: 0 for role in ROLES}
        self.bytes_written = 0
        self.stopped = False
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self._sink = self.output_path.open("xb")

    def _identity(self, pid: int):
        stat = _stat(self.proc_root / str(pid) / "stat")
        if stat["state"] in ("Z", "X"):
            return None
        return stat["starttime"]

    def register_exec(self, role: str, pid: int, *, expected_identity: str | None = None) -> bool:
        """Register a target from an exec/session record with PID reuse checks.

        When expected_identity is supplied by a trusted session record, it must
        match Linux boot_id:starttime. Otherwise cmdline argv[0]/script or Linux
        comm must independently identify the requested role.
        """
        if role not in ROLES or isinstance(pid, bool) or not isinstance(pid, int) or pid <= 1:
            return False
        base = self.proc_root / str(pid)
        try:
            argv = _cmdline(base / "cmdline")
            comm = _read(base / "comm").strip()
            identity = self._identity(pid)
            if identity is None:
                return False
            if expected_identity is not None:
                boot_id = _read(self.proc_root / "sys/kernel/random/boot_id").strip()
                if expected_identity != f"{boot_id}:{identity}":
                    return False
                source = "session+identity"
            else:
                if _role(argv) != role and Path(comm).name != role:
                    return False
                source = "exec_record+cmdline/comm"
        except (OSError, ValueError, IndexError):
            return False
        self.targets[role] = {"pid": pid, "starttime": identity, "argv": argv,
                              "source": source}
        return True

    def discover(self, now_ns: int | None = None) -> None:
        """Find unregistered target processes by cmdline/comm at bounded intervals."""
        unresolved = set(ROLES) - set(self.targets)
        now = self.clock() if now_ns is None else now_ns
        if not unresolved or (self._last_discovery_ns is not None and
                              now - self._last_discovery_ns < self.discovery_interval_ns):
            return
        self._last_discovery_ns = now
        try:
            entries = list(self.proc_root.iterdir())
        except OSError:
            return
        for entry in entries:
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            try:
                argv = _cmdline(entry / "cmdline")
                comm = _read(entry / "comm").strip()
                role = _role(argv) or next((name for name in ROLES
                    if Path(comm).name == name or (name == "gpu-host" and "gpu-host" in comm)), None)
                if role is None or role not in unresolved:
                    continue
                identity = self._identity(pid)
                if identity is not None:
                    self.targets[role] = {"pid": pid, "starttime": identity,
                                          "argv": argv, "source": "cmdline/comm"}
            except (OSError, ValueError, IndexError):
                continue

    def _thread_sample(self, role: str, pid: int, process_start: int, tid: int):
        base = self.proc_root / str(pid) / "task" / str(tid)
        try:
            stat = _stat(base / "stat")
            if stat["state"] in ("Z", "X"):
                return None
            sched = [int(v) for v in _read(base / "schedstat").split()[:3]]
            if len(sched) < 3:
                raise ValueError("short schedstat")
            thread_start = stat["starttime"]
            key = (role, pid, process_start, tid, thread_start)
            cpu_ticks = stat["utime"] + stat["stime"]
            status = {}
            for line in _read(base / "status").splitlines():
                k, sep, val = line.partition(":")
                if sep and k in ("Cpus_allowed_list", "voluntary_ctxt_switches", "nonvoluntary_ctxt_switches"):
                    status[k] = val.strip()
            def parse_optional_int(raw):
                if raw is None:
                    return None
                try:
                    return int(raw)
                except ValueError:
                    return None
            vol_ctxt = parse_optional_int(status.get("voluntary_ctxt_switches"))
            nonvol_ctxt = parse_optional_int(status.get("nonvoluntary_ctxt_switches"))
            minflt = stat["minflt"]
            majflt = stat["majflt"]
            prior = self.previous.get(key)
            self.previous[key] = (cpu_ticks, sched[0], sched[1], minflt, majflt, vol_ctxt, nonvol_ctxt)
            delta_ticks = max(0, cpu_ticks - prior[0]) if prior else 0
            delta_runtime = max(0, sched[0] - prior[1]) if prior else 0
            delta_wait = max(0, sched[1] - prior[2]) if prior else 0
            delta_minflt = max(0, minflt - prior[3]) if prior and prior[3] is not None else None
            delta_majflt = max(0, majflt - prior[4]) if prior and prior[4] is not None else None
            delta_vol_ctxt = (max(0, vol_ctxt - prior[5])
                              if prior and vol_ctxt is not None and prior[5] is not None else None)
            delta_nonvol_ctxt = (max(0, nonvol_ctxt - prior[6])
                                 if prior and nonvol_ctxt is not None and prior[6] is not None else None)
            try:
                wchan = _read(base / "wchan").strip()[:128]
                wchan_status = "observed"
            except (OSError, ValueError):
                wchan = None
                wchan_status = "unavailable"
            return {"tid": tid, "state": stat["state"], "wchan": wchan,
                    "wchan_status": wchan_status,
                    "cpu_seconds_delta": delta_ticks / self.ticks,
                    "sched_runtime_ns_delta": delta_runtime,
                    "runqueue_wait_ns_delta": delta_wait, "sched_timeslices_total": sched[2],
                    "minflt_delta": delta_minflt, "majflt_delta": delta_majflt,
                    "voluntary_ctxt_switches_delta": delta_vol_ctxt,
                    "nonvoluntary_ctxt_switches_delta": delta_nonvol_ctxt,
                    "nice": stat["nice"], "cpu": stat["cpu"], "thread_starttime": stat["starttime"],
                    "cpus_allowed_list": status.get("Cpus_allowed_list"),
                    "baseline": prior is None}
        except (OSError, ValueError, IndexError):
            return None

    def _process_threads(self, role: str, target: dict) -> list:
        pid, identity = target["pid"], target["starttime"]
        try:
            current_identity = self._identity(pid)
        except (OSError, ValueError, IndexError):
            current_identity = None  # The process may exit between discovery and this read.
        if current_identity != identity:
            self.targets.pop(role, None)
            self._last_discovery_ns = None
            self.missing_process[role] += 1
            for key in [key for key in self.previous if key[0] == role and key[1] == pid and key[2] == identity]:
                del self.previous[key]
            return []
        task_dir = self.proc_root / str(pid) / "task"
        try:
            tids = [int(p.name) for p in task_dir.iterdir() if p.name.isdigit()]
        except OSError:
            self.missing[role] += 1
            return []
        result = []
        seen = set()
        for tid in tids:
            item = self._thread_sample(role, pid, identity, tid)
            if item is None:
                continue  # Thread exited while sampling; it is not a zero-CPU observation.
            result.append(item)
            seen.add((role, pid, identity, tid, item["thread_starttime"]))
        old_keys = [key for key in self.previous if key[0] == role and key[1] == pid and key[2] == identity]
        self.missing[role] += sum(key not in seen for key in old_keys)
        for key in old_keys:
            if key not in seen:
                del self.previous[key]
        return result

    def _cgroup(self) -> dict:
        def optional(name):
            try:
                return _read(self.cgroup_dir / name)[:4096].strip()
            except OSError:
                return None
        try:
            cpu_stat = _key_values(self.cgroup_dir / "cpu.stat")
        except OSError:
            cpu_stat = None
        try:
            memory_events = _key_values(self.cgroup_dir / "memory.events")
        except OSError:
            memory_events = None
        try:
            memory_stat = {key: value for key, value in _key_values(self.cgroup_dir / "memory.stat").items()
                           if key in MEMORY_STAT_KEYS}
        except OSError:
            memory_stat = None
        def number(name):
            value = optional(name)
            try:
                return int(value) if value is not None else None
            except ValueError:
                return None
        return {"cpu_stat": cpu_stat, "memory_events": memory_events,
                "memory_stat_bytes": memory_stat,
                "memory_current_bytes": number("memory.current"),
                "memory_swap_current_bytes": number("memory.swap.current"),
                "cpu_pressure": optional("cpu.pressure"),
                "memory_pressure": optional("memory.pressure")}

    def sample(self) -> bool:
        """Write one JSONL sample; return False after stop or output bound."""
        if self.stopped:
            return False
        now_ns = self.clock()
        self.discover(now_ns)
        sample = {"monotonic_ns": now_ns, "cgroup": self._cgroup(), "processes": {},
                  "missing_process_samples": self.missing_process.copy()}
        for role in ROLES:
            target = self.targets.get(role)
            if target is None:
                self.missing_process[role] += 1
                sample["missing_process_samples"][role] = self.missing_process[role]
                sample["processes"][role] = {"status": "not_found", "threads": []}
                continue
            threads = self._process_threads(role, target)
            status = "identity_changed" if role not in self.targets else ("observed" if threads else "no_threads_observed")
            sample["missing_process_samples"][role] = self.missing_process[role]
            sample["processes"][role] = {"status": status,
                                         "pid": target["pid"], "starttime": target["starttime"],
                                         "mapping": target["source"], "threads": threads,
                                         "missing_thread_samples": self.missing[role]}
        encoded = (json.dumps(sample, separators=(",", ":"), sort_keys=True) + "\n").encode()
        if self.bytes_written + len(encoded) > self.max_bytes:
            self.stopped = True
            self.close()
            return False
        self._sink.write(encoded)
        self._sink.flush()
        self.bytes_written += len(encoded)
        return True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
        return False

    def close(self) -> None:
        if not self._sink.closed:
            self._sink.close()
        self.stopped = True

    def run(self, stop_event) -> None:
        """Sample at the configured cadence until stop_event or the file bound."""
        deadline = time.monotonic()
        try:
            while not stop_event.is_set() and self.sample():
                deadline += self.interval_s
                stop_event.wait(max(0, deadline - time.monotonic()))
        finally:
            self.close()
