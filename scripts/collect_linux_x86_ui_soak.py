#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded per-session resource and panel-frame observations for Linux x86 runs."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import signal
import sys
import threading
import time
import urllib.request

from boot90_sampler import Boot90Sampler

ROLES = ("ikernel", "gpu-host", "web-panel", "host-network", "host-audio",
         "shared_tb_async_writer")
MAX_RESPONSE = 1024 * 1024
MAX_JSONL = 16 * 1024 * 1024


def _unknown(reason: str) -> dict:
    return {"unknown": reason}


def _read_json(path: Path):
    try:
        if path.stat().st_size > MAX_RESPONSE:
            return None
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def proc_identity(pid: int, proc_root: Path = Path("/proc")) -> str | None:
    try:
        fields = (proc_root / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
        if fields[0] in ("Z", "X"):
            return None
        boot = (proc_root / "sys/kernel/random/boot_id").read_text().strip()
        return f"{boot}:{fields[19]}"
    except (OSError, IndexError):
        return None


def _stat_cpu(pid: int, proc_root: Path):
    fields = (proc_root / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
    return int(fields[11]), int(fields[12])


def _status_fields(path: Path) -> dict[str, str]:
    result = {}
    for line in path.read_text().splitlines():
        key, sep, value = line.partition(":")
        if sep:
            result[key] = value.strip()
    return result


def _cgroup_snapshot(pid: int, proc_root: Path, cgroup_root: Path) -> dict:
    try:
        rows = (proc_root / str(pid) / "cgroup").read_text().splitlines()
        unified = next(row.split(":", 2)[2] for row in rows if row.startswith("0::"))
        relative = Path(unified.lstrip("/"))
        directory = cgroup_root / relative
        if cgroup_root.resolve() not in (directory.resolve(), *directory.resolve().parents):
            return {"path": unified, "status": "unknown", "reason": "cgroup escapes mount"}
    except (OSError, StopIteration, ValueError) as error:
        return {"status": "unknown", "reason": f"cgroup identity unavailable: {error}"}
    values = {}
    for name, key in (("cpu.stat", "cpu_stat"), ("io.stat", "io_stat"),
                      ("memory.current", "memory_current_bytes"),
                      ("pids.current", "pids_current")):
        try:
            text = (directory / name).read_text().strip()
            if name.endswith(".stat"):
                values[key] = [line.split() for line in text.splitlines()]
            else:
                values[key] = int(text)
        except (OSError, ValueError) as error:
            values[key] = _unknown(str(error))
    values.update(path=unified, scope="exact process cgroup; may include unrelated processes")
    return values


def self_cgroup_snapshot(proc_root: Path = Path("/proc"),
                         cgroup_root: Path = Path("/sys/fs/cgroup")) -> dict:
    """Read the collector's exact cgroup; callers should place the run in its own scope."""
    try:
        rows = (proc_root / "self/cgroup").read_text().splitlines()
        unified = next(row.split(":", 2)[2] for row in rows if row.startswith("0::"))
        directory = cgroup_root / Path(unified.lstrip("/"))
        resolved_root, resolved = cgroup_root.resolve(), directory.resolve()
        if resolved != resolved_root and resolved_root not in resolved.parents:
            return {"status": "unknown", "reason": "collector cgroup escapes mount", "path": unified}
        cpu_fields = {}
        for line in (directory / "cpu.stat").read_text().splitlines():
            fields = line.split()
            if len(fields) == 2 and fields[1].isdigit():
                cpu_fields[fields[0]] = int(fields[1])
        io_read = io_write = 0
        try:
            for line in (directory / "io.stat").read_text().splitlines():
                for field in line.split()[1:]:
                    key, sep, value = field.partition("=")
                    if sep and value.isdigit() and key == "rbytes":
                        io_read += int(value)
                    elif sep and value.isdigit() and key == "wbytes":
                        io_write += int(value)
        except OSError as error:
            io_read = io_write = _unknown(f"io.stat unavailable: {error}")
        memory_events = {}
        try:
            for line in (directory / "memory.events").read_text().splitlines():
                fields = line.split()
                if len(fields) == 2 and fields[1].isdigit():
                    memory_events[fields[0]] = int(fields[1])
        except OSError:
            memory_events = None
        try:
            memory_peak = int((directory / "memory.peak").read_text().strip())
        except (OSError, ValueError):
            memory_peak = None
        return {"status": "observed", "path": unified,
                "cpu_usage_usec": cpu_fields.get("usage_usec"),
                "cpu_throttled_usec": cpu_fields.get("throttled_usec"),
                "cpu_nr_throttled": cpu_fields.get("nr_throttled"),
                "read_bytes": io_read, "write_bytes": io_write,
                "memory_current_bytes": int((directory / "memory.current").read_text().strip()),
                "memory_peak_bytes": memory_peak,
                "memory_events": memory_events,
                "pids_current": int((directory / "pids.current").read_text().strip()),
                "scope": "whole observed cgroup; includes collector and all members; dedication is not verified"}
    except (OSError, StopIteration, ValueError) as error:
        return {"status": "unknown", "reason": f"collector cgroup metrics unavailable: {error}"}


def cgroup_window_delta(first: dict, last: dict, peaks: dict | None = None) -> dict:
    """Compute full-window counters only when both endpoints name the same cgroup."""
    if first.get("status") != "observed" or last.get("status") != "observed":
        return {"status": "unknown", "reason": "cgroup endpoint unavailable",
                "first": first, "last": last}
    if first.get("path") != last.get("path"):
        return {"status": "unknown", "reason": "collector cgroup path changed",
                "first_path": first.get("path"), "last_path": last.get("path")}
    counters = {}
    for key in ("cpu_usage_usec", "cpu_throttled_usec", "cpu_nr_throttled", "read_bytes", "write_bytes"):
        a, b = first.get(key), last.get(key)
        counters[key] = max(0, b - a) if isinstance(a, int) and isinstance(b, int) else _unknown("counter missing at an endpoint")
    peaks = peaks or {}
    first_events, last_events = first.get("memory_events"), last.get("memory_events")
    event_delta = {}
    if isinstance(first_events, dict) and isinstance(last_events, dict):
        for name in sorted(set(first_events) | set(last_events)):
            a, b = first_events.get(name), last_events.get(name)
            event_delta[name] = max(0, b - a) if isinstance(a, int) and isinstance(b, int) else _unknown("event counter absent at endpoint")
    else:
        event_delta = _unknown("memory.events unavailable at endpoint")
    return {"status": "observed", "path": first["path"], "counters": counters,
            "memory_peak_bytes_at_end": (last.get("memory_peak_bytes") if last.get("memory_peak_bytes") is not None
                                         else _unknown("memory.peak unavailable")),
            "memory_events_delta": event_delta,
            "memory_current_sampled_peak_bytes": peaks.get("memory_current_bytes", _unknown("no cgroup sample")),
            "pids_current_sampled_peak": peaks.get("pids_current", _unknown("no cgroup sample")),
            "scope": "whole observed cgroup; includes collector and all members; dedication is not verified"}


def capture_process(role: str, record: dict, *, proc_root: Path = Path("/proc"),
                    cgroup_root: Path = Path("/sys/fs/cgroup"), ticks_per_second=None) -> dict:
    pid, expected = record.get("pid"), record.get("start")
    base = {"pid": pid, "expected_identity": expected}
    if not isinstance(pid, int) or pid <= 1 or not isinstance(expected, str):
        return {**base, "identity_status": "unknown", "reason": "session metadata lacks pid/start"}
    before = proc_identity(pid, proc_root)
    if before is None or before != expected:
        return {**base, "identity_status": "unknown", "reason": "PID missing, exited, or identity changed"}
    try:
        user_ticks, system_ticks = _stat_cpu(pid, proc_root)
        ticks = ticks_per_second or os.sysconf("SC_CLK_TCK")
        status = _status_fields(proc_root / str(pid) / "status")
        io = {}
        for line in (proc_root / str(pid) / "io").read_text().splitlines():
            key, sep, value = line.partition(":")
            if sep and key in ("read_bytes", "write_bytes", "rchar", "wchar"):
                io[key] = int(value.strip())
        pss_kib = None
        try:
            for line in (proc_root / str(pid) / "smaps_rollup").read_text().splitlines():
                if line.startswith("Pss:"):
                    pss_kib = int(line.split()[1])
                    break
        except OSError:
            pass
        fd_count = len(list((proc_root / str(pid) / "fd").iterdir()))
        executable = os.readlink(proc_root / str(pid) / "exe")
        after = proc_identity(pid, proc_root)
        if after != expected:
            return {**base, "identity_status": "unknown", "reason": "PID identity changed during sample"}
    except (OSError, ValueError, IndexError, TypeError) as error:
        return {**base, "identity_status": "verified", "status": "partial",
                "reason": str(error)}
    return {**base, "identity_status": "verified", "executable": executable,
            "cpu_seconds": (user_ticks + system_ticks) / ticks,
            "read_write_bytes": io,
            "pss_kib": pss_kib if pss_kib is not None else _unknown("smaps_rollup Pss absent"),
            "fd_count": fd_count,
            "thread_count": int(status["Threads"]) if "Threads" in status else _unknown("Threads absent"),
            "cgroup": _cgroup_snapshot(pid, proc_root, cgroup_root)}


class FrameTracker:
    def __init__(self, launch_ns: int):
        self.launch_ns = launch_ns
        self.seen = set()
        self.stream_id = None
        self.last_sequence = None
        self.last_frame_ns = None
        self.last_epoch = None
        self.fresh_frames = 0
        self.old_frames = 0
        self.unsequenced_frames = 0
        self.sequence_gaps = 0
        self.first_frame_ns = None
        self.second_frame_ns = None
        self.first_observed_ns = None
        self.intervals_ms = []
        self.recv_ms = []
        self.encode_ms = []
        self.queue_ms = []

    def observe(self, payload: dict, observed_ns: int) -> list:
        new_records = []
        stream = payload.get("stream_id")
        generation = payload.get("connection_generation")
        if not isinstance(stream, str) or not stream or not isinstance(generation, int):
            stream, generation = None, None
        self.stream_id = stream
        frames = payload.get("recent_frames")
        if not isinstance(frames, list):
            return new_records
        for frame in frames:
            if not isinstance(frame, dict):
                continue
            sequence, stamp = frame.get("sequence", frame.get("frame")), frame.get("monotonic_ns")
            if not isinstance(sequence, int) or not isinstance(stamp, int):
                self.unsequenced_frames += 1
                new_records.append(frame)
                continue
            key = (stream, generation, sequence, stamp)
            if key in self.seen:
                continue
            self.seen.add(key)
            new_records.append(frame)
            if stamp < self.launch_ns:
                self.old_frames += 1
                continue
            self.fresh_frames += 1
            if self.first_frame_ns is None or stamp < self.first_frame_ns:
                if self.first_frame_ns is not None and (self.second_frame_ns is None or self.first_frame_ns < self.second_frame_ns):
                    self.second_frame_ns = self.first_frame_ns
                self.first_frame_ns = stamp
            elif stamp > self.first_frame_ns and (self.second_frame_ns is None or stamp < self.second_frame_ns):
                self.second_frame_ns = stamp
            self.first_observed_ns = observed_ns if self.first_observed_ns is None else min(self.first_observed_ns, observed_ns)
            epoch = (stream, generation)
            if self.last_sequence is not None and epoch == self.last_epoch:
                if sequence > self.last_sequence + 1:
                    self.sequence_gaps += sequence - self.last_sequence - 1
                if sequence > self.last_sequence and self.last_frame_ns is not None and stamp > self.last_frame_ns:
                    self.intervals_ms.append((stamp - self.last_frame_ns) / 1_000_000)
            if self.last_sequence is None or epoch != self.last_epoch or sequence >= self.last_sequence:
                self.last_sequence, self.last_frame_ns = sequence, stamp
                self.last_epoch = epoch
            for name, dest in (("recv_ms", self.recv_ms), ("encode_ms", self.encode_ms),
                               ("queue_ms", self.queue_ms)):
                value = frame.get(name)
                if isinstance(value, (int, float)) and value >= 0:
                    dest.append(float(value))
        return new_records

    @staticmethod
    def _stats(values):
        if not values:
            return _unknown("no frame samples")
        ordered = sorted(values)
        return {"count": len(ordered), "min": ordered[0], "median": ordered[len(ordered) // 2],
                "max": ordered[-1]}

    def summary(self):
        return {"fresh_frame_count": self.fresh_frames, "old_history_count": self.old_frames,
                "unsequenced_frame_count": self.unsequenced_frames,
                "unobserved_publication_sequence_count": self.sequence_gaps,
                "stream_id": self.stream_id if self.stream_id else _unknown("stream identity unavailable"),
                "last_sequence": self.last_sequence,
                "last_frame_monotonic_ns": self.last_frame_ns,
                "first_fresh_frame_monotonic_ns": self.first_frame_ns,
                "first_fresh_frame_observed_monotonic_ns": self.first_observed_ns,
                "freshness_status": "observed" if self.first_frame_ns is not None else "no_fresh_frame_observed",
                "first_frame_after_launch_s": ((self.first_frame_ns - self.launch_ns) / 1e9
                                                if self.first_frame_ns is not None else None),
                "first_frame_observed_after_launch_s": ((self.first_observed_ns - self.launch_ns) / 1e9
                                                        if self.first_observed_ns is not None else None),
                "home_verified": _unknown("visual verification was not supplied to collector"),
                "frame_source_scope": "panel publication metrics; not input-to-glass",
                "frame_interval_ms": self._stats(self.intervals_ms),
                "recv_ms": self._stats(self.recv_ms), "encode_ms": self._stats(self.encode_ms),
                "queue_ms": self._stats(self.queue_ms)}


def cache_identity(state: dict) -> dict:
    value = state.get("shared_tb_store")
    if not isinstance(value, str) or not value:
        return {"status": "unknown", "reason": "session has no shared TB store path"}
    path = Path(value)
    try:
        info = path.stat()
        if not path.is_file():
            raise OSError("store path is not a regular file")
        return {"status": "observed", "path": str(path), "device": info.st_dev,
                "inode": info.st_ino, "size_bytes": info.st_size, "mtime_ns": info.st_mtime_ns}
    except OSError as error:
        return {"status": "unknown", "path": str(path), "reason": str(error)}


def same_store_object(first: dict, second: dict) -> bool | None:
    if first.get("status") != "observed" or second.get("status") != "observed":
        return None
    return (first.get("device"), first.get("inode")) == (second.get("device"), second.get("inode"))


def writer_summary(state_dir: Path, session: dict) -> dict:
    writer = session.get("shared_tb_async_writer")
    if not isinstance(writer, dict):
        return {"status": "unknown", "reason": "no async writer record"}
    path = state_dir / "shared-tb-writer.log"
    try:
        text = path.read_text(errors="replace")[-65536:]
    except OSError as error:
        return {"status": "unknown", "reason": f"writer log unavailable: {error}"}
    matches = re.findall(r"received=(\d+) stored=(\d+) rejected=(\d+) errors=(\d+) loss_possible=(\d+)", text)
    if not matches:
        return {"status": "pending", "reason": "writer final counters not present yet"}
    received, stored, rejected, errors, loss = map(int, matches[-1])
    return {"status": "observed", "pid": writer.get("pid"), "received": received,
            "stored": stored, "rejected": rejected, "errors": errors,
            "loss_possible": bool(loss)}


def fetch_metrics(url: str, timeout: float) -> dict:
    with urllib.request.urlopen(url.rstrip("/") + "/api/metrics", timeout=timeout) as response:
        data = response.read(MAX_RESPONSE + 1)
    if len(data) > MAX_RESPONSE:
        raise ValueError("panel metrics response exceeds 1 MiB")
    result = json.loads(data)
    if not isinstance(result, dict):
        raise ValueError("panel metrics root is not an object")
    return result


def _milestone_observed(monotonic_ns: int, t0_ns: int, source: str, *,
                        sampled: bool = False, resolution_s: float | None = None) -> dict:
    entry = {
        "status": "observed",
        "monotonic_ns": monotonic_ns,
        "relative_s": (monotonic_ns - t0_ns) / 1e9,
        "source": source,
        "sampled": sampled,
    }
    if sampled and resolution_s is not None:
        entry["resolution_s"] = resolution_s
    return entry


def _milestone_unknown(reason: str) -> dict:
    return {"status": "unknown", "reason": reason}


def classify_boot_target(relative_s: float, target_s: float = 30.0) -> str:
    """Classify a relative boot duration against the target threshold."""
    return "pass" if relative_s <= target_s else "fail"


def _parse_log_ns(text: str, pattern: str) -> int | None:
    match = re.search(pattern, text)
    return int(match.group(1)) if match else None


def _scan_log_milestones(
    path: Path,
    patterns: tuple[tuple[str, bytes, re.Pattern[bytes]], ...],
) -> tuple[bool, dict[str, int]]:
    """Stream a regular log file line-by-line (skipping FIFOs) and extract ns= timestamps."""
    if not path.is_file() or path.is_symlink():
        return False, {}
    try:
        handle = path.open("rb")
    except OSError:
        return False, {}
    found: dict[str, int] = {}
    with handle:
        for line in handle:
            if b"ns=" not in line:
                continue
            for name, needle, regex in patterns:
                if name in found or needle not in line:
                    continue
                match = regex.search(line)
                if match:
                    found[name] = int(match.group(1))
            if len(found) == len(patterns):
                break
    return True, found


_IKERNEL_LOG_PATTERNS: tuple[tuple[str, bytes, re.Pattern[bytes]], ...] = (
    ("ikernel_entry", b"ikernel_entry", re.compile(rb"\bikernel_entry\b[^\n]*\bns=(\d+)")),
    ("fsck_start", b"fsck_start", re.compile(rb"\bfsck_start\b[^\n]*\bns=(\d+)")),
    ("fsck_end", b"fsck_end", re.compile(rb"\bfsck_end\b[^\n]*\bns=(\d+)")),
    ("exec_launchd", b"exec_launchd", re.compile(rb"\bexec_launchd\b[^\n]*\bns=(\d+)")),
    ("spawn_backboardd", b"spawn_backboardd", re.compile(rb"\bspawn_backboardd\b[^\n]*\bns=(\d+)")),
    ("exit_backboardd", b"exit_backboardd", re.compile(rb"\bexit_backboardd\b[^\n]*\bns=(\d+)")),
    ("spawn_SpringBoard", b"spawn_SpringBoard", re.compile(rb"\bspawn_SpringBoard\b[^\n]*\bns=(\d+)")),
    ("exit_SpringBoard", b"exit_SpringBoard", re.compile(rb"\bexit_SpringBoard\b[^\n]*\bns=(\d+)")),
    ("first_gpu_submit", b"gpu_submit", re.compile(rb"\b(?:first_gpu_submit|gpu_submit)\b[^\n]*\bns=(\d+)")),
)
_GPU_HOST_LOG_PATTERNS: tuple[tuple[str, bytes, re.Pattern[bytes]], ...] = (
    ("first_gpu_submit", b"gpu_submit", re.compile(rb"\b(?:first_gpu_submit|gpu_submit)\b[^\n]*\bns=(\d+)")),
)


def build_boot_milestones(
    *,
    t0_ns: int,
    state_dir: Path,
    session: dict,
    tracker: FrameTracker,
    first_connected_window: tuple[int, int] | None,
    interval_s: float,
    observer: dict | None = None,
) -> dict:
    """Build boot_milestones from session metadata, logs, panel metrics, and observer."""
    milestones: dict = {"t0_ns": t0_ns}

    session_start_ns = session.get("session_start_ns", session.get("session_start_command_ns"))
    if isinstance(session_start_ns, int):
        milestones["session_start"] = _milestone_observed(session_start_ns, t0_ns, "session")
    else:
        milestones["session_start"] = _milestone_unknown(
            "session_start timestamp not present in session.json" if session else "session.json unavailable"
        )

    ikernel_ok, ikernel_found = _scan_log_milestones(state_dir / "ikernel.log", _IKERNEL_LOG_PATTERNS)

    for name in (
        "ikernel_entry",
        "fsck_start",
        "fsck_end",
        "exec_launchd",
        "spawn_backboardd",
        "exit_backboardd",
        "spawn_SpringBoard",
        "exit_SpringBoard",
    ):
        if not ikernel_ok:
            milestones[name] = _milestone_unknown("ikernel.log unavailable")
        else:
            ts = ikernel_found.get(name)
            milestones[name] = (
                _milestone_observed(ts, t0_ns, "ikernel_log")
                if ts is not None
                else _milestone_unknown(f"{name} not found in ikernel.log")
            )

    if first_connected_window is not None:
        milestones["first_connected"] = _milestone_observed(
            first_connected_window[1], t0_ns, "panel_metrics",
            sampled=True, resolution_s=interval_s,
        )
    else:
        milestones["first_connected"] = _milestone_unknown("connected was never observed")

    gpu_ok, gpu_found = _scan_log_milestones(state_dir / "gpu-host.log", _GPU_HOST_LOG_PATTERNS)
    gpu_submit_ns = gpu_found.get("first_gpu_submit") if gpu_ok else None
    gpu_submit_source = "gpu_host_log" if gpu_submit_ns is not None else None
    if gpu_submit_ns is None and ikernel_ok:
        gpu_submit_ns = ikernel_found.get("first_gpu_submit")
        if gpu_submit_ns is not None:
            gpu_submit_source = "ikernel_log"
    if gpu_submit_ns is not None and gpu_submit_source is not None:
        milestones["first_gpu_submit"] = _milestone_observed(gpu_submit_ns, t0_ns, gpu_submit_source)
    else:
        milestones["first_gpu_submit"] = _milestone_unknown("no GPU submit timestamp in gpu-host.log or ikernel.log")

    milestones["frame_1"] = (
        _milestone_observed(tracker.first_frame_ns, t0_ns, "panel_metrics")
        if tracker.first_frame_ns is not None
        else _milestone_unknown("frame_1 not observed")
    )
    milestones["frame_2"] = (
        _milestone_observed(tracker.second_frame_ns, t0_ns, "panel_metrics")
        if tracker.second_frame_ns is not None
        else _milestone_unknown("frame_2 not observed")
    )

    obs = observer or {}
    for name in ("home_a", "input", "home_b_response"):
        ts = obs.get(name)
        if isinstance(ts, int):
            milestones[name] = _milestone_observed(ts, t0_ns, "observer")
        else:
            milestones[name] = _milestone_unknown("observer event not supplied to collector")

    return milestones


def sampler_cgroup_dir(proc_root: Path, cgroup_root: Path) -> Path:
    """Resolve this collector's unified cgroup without permitting mount escape."""
    rows = (proc_root / "self/cgroup").read_text().splitlines()
    unified = next(row.split(":", 2)[2] for row in rows if row.startswith("0::"))
    root = cgroup_root.resolve()
    directory = (cgroup_root / Path(unified.lstrip("/"))).resolve()
    if directory != root and root not in directory.parents:
        raise ValueError("collector cgroup escapes cgroup mount")
    return directory


def collect(args, stop_event: threading.Event | None = None, boot_metrics: bool | None = None) -> dict:
    stop_event = stop_event or threading.Event()
    state_dir, output = Path(args.state_dir), Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    sample_count = 0
    profile_enabled = bool(getattr(args, "boot90_profile", False))
    profile_interval_s = getattr(args, "boot90_profile_interval_s", 1.0)
    profile_proc_root = Path(getattr(args, "profile_proc_root", "/proc"))
    with ExitStack() as stack:
        sink = stack.enter_context(output.open("xb"))
        profile = None
        if profile_enabled:
            try:
                profile_cgroup = sampler_cgroup_dir(profile_proc_root, Path(args.cgroup_root))
            except (OSError, StopIteration, ValueError) as error:
                raise RuntimeError(f"boot90 profile cannot resolve collector cgroup: {error}") from error
            profile_path = output.with_name(output.stem + ".boot90-profile.jsonl")
            profile = stack.enter_context(Boot90Sampler(
                profile_path, profile_cgroup, proc_root=profile_proc_root,
                interval_s=profile_interval_s, max_bytes=16 * 1024 * 1024))
        tracker = FrameTracker(args.launch_monotonic_ns)
        last_profile_ns = None
        first_api_window = first_connected_window = None
        errors = 0
        last_session = {}
        process_bounds = {}
        collector_cpu_start = time.process_time_ns()
        started = time.monotonic_ns()
        cgroup_root = Path(args.cgroup_root)
        cgroup_first = self_cgroup_snapshot(cgroup_root=cgroup_root)
        cgroup_last = cgroup_first
        cgroup_peaks = {}
        deadline = time.monotonic() + args.duration_s
        while not stop_event.is_set() and time.monotonic() < deadline:
            sample_start = time.monotonic_ns()
            if profile is not None and (last_profile_ns is None or sample_start - last_profile_ns >= int(profile_interval_s * 1_000_000_000)):
                if profile.sample():
                    last_profile_ns = sample_start
                else:
                    profile = None
            cgroup_last = self_cgroup_snapshot(cgroup_root=cgroup_root)
            if cgroup_last.get("status") == "observed":
                for key in ("memory_current_bytes", "pids_current"):
                    if isinstance(cgroup_last.get(key), int):
                        cgroup_peaks[key] = max(cgroup_peaks.get(key, cgroup_last[key]), cgroup_last[key])
            session = _read_json(state_dir / "session.json") or {}
            if session:
                last_session = session
            gpu_host = session.get("gpu-host")
            if profile is not None and isinstance(gpu_host, dict):
                profile.register_exec("gpu-host", gpu_host.get("pid"),
                                      expected_identity=gpu_host.get("start"))
            process_data = {}
            for role in ROLES:
                record = session.get(role)
                process_data[role] = (capture_process(role, record, cgroup_root=Path(args.cgroup_root)) if isinstance(record, dict)
                                      else {"identity_status": "unknown", "reason": "session record absent"})
                sample = process_data[role]
                if sample.get("identity_status") == "verified" and "cpu_seconds" in sample:
                    bound = process_bounds.setdefault(role, {"identity": sample.get("expected_identity"),
                                                              "first": sample, "last": sample})
                    if bound["identity"] == sample.get("expected_identity"):
                        bound["last"] = sample
            panel = None
            panel_error = None
            try:
                panel = fetch_metrics(args.panel_url, args.http_timeout_s)
                if first_api_window is None:
                    first_api_window = (sample_start, time.monotonic_ns())
                new_frames = tracker.observe(panel, time.monotonic_ns())
                # The API repeats a rolling window on every poll. Keep each
                # identified frame once in JSONL without changing tracker stats
                # or confusing an idle screen with newly delivered frames.
                panel = dict(panel, recent_frames=new_frames,
                             recent_frames_reported_count=len(panel.get("recent_frames", []))
                             if isinstance(panel.get("recent_frames"), list) else None,
                             recent_frames_compacted=True)
                if panel.get("connected") is True and first_connected_window is None:
                    first_connected_window = (sample_start, time.monotonic_ns())
            except (OSError, ValueError, TypeError) as error:
                errors += 1
                panel_error = str(error)
            sample_end = time.monotonic_ns()
            row = {"schema": "linux_x86_ui_soak_sample.v1", "run_id": args.run_id,
                   "arm": args.arm, "sample_start_monotonic_ns": sample_start,
                   "sample_end_monotonic_ns": sample_end,
                   "session_state": "observed" if session else "not_yet_available",
                   "whole_run_cgroup": cgroup_last,
                   "processes": process_data, "panel": panel if panel is not None else {"unknown": panel_error},
                   "store": cache_identity(session), "writer": writer_summary(state_dir, session)}
            encoded = (json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n").encode()
            if sink.tell() + len(encoded) > args.max_output_bytes:
                raise RuntimeError("metrics JSONL reached configured byte bound")
            sink.write(encoded)
            sink.flush()
            sample_count += 1
            remaining = max(0.0, args.interval_s - (time.monotonic_ns() - sample_start) / 1e9)
            stop_event.wait(remaining)
        finished = time.monotonic_ns()
        cgroup_last = self_cgroup_snapshot(cgroup_root=cgroup_root)
        if cgroup_last.get("status") == "observed":
            for key in ("memory_current_bytes", "pids_current"):
                if isinstance(cgroup_last.get(key), int):
                    cgroup_peaks[key] = max(cgroup_peaks.get(key, cgroup_last[key]), cgroup_last[key])
    collector_cpu_ns = time.process_time_ns() - collector_cpu_start
    resource_deltas = {}
    for role, bound in process_bounds.items():
        first, last = bound["first"], bound["last"]
        def delta(key):
            start = first.get(key)
            end = last.get(key)
            return end - start if isinstance(start, (int, float)) and isinstance(end, (int, float)) else _unknown("field unavailable at window boundary")
        first_io, last_io = first.get("read_write_bytes", {}), last.get("read_write_bytes", {})
        io_delta = {}
        for key in ("read_bytes", "write_bytes"):
            if isinstance(first_io, dict) and isinstance(last_io, dict) and key in first_io and key in last_io:
                io_delta[key] = max(0, last_io[key] - first_io[key])
            else:
                io_delta[key] = _unknown("process I/O counter unavailable at window boundary")
        resource_deltas[role] = {"identity": bound["identity"],
                                 "cpu_seconds": max(0, delta("cpu_seconds")),
                                 "read_write_bytes": io_delta,
                                 "last_pss_kib": last.get("pss_kib", _unknown("PSS unavailable")),
                                 "last_fd_count": last.get("fd_count", _unknown("FD count unavailable")),
                                 "last_thread_count": last.get("thread_count", _unknown("thread count unavailable"))}
    result = {"schema": "linux_x86_ui_soak_summary.v1", "run_id": args.run_id, "arm": args.arm,
              "window_monotonic_ns": {"start": args.launch_monotonic_ns, "collector_start": started,
                                      "end": finished},
              "sample_count": sample_count, "panel_request_errors": errors,
              "first_metrics_response_after_launch_s_bounds": (
                  [(point - args.launch_monotonic_ns) / 1e9 for point in first_api_window]
                  if first_api_window else _unknown("no successful metrics response")),
              "first_connected_observation_after_launch_s_bounds": (
                  [(point - args.launch_monotonic_ns) / 1e9 for point in first_connected_window]
                  if first_connected_window else _unknown("connected was never observed")),
              "collector_process_cpu_seconds": collector_cpu_ns / 1e9,
              "whole_run_cgroup_window": cgroup_window_delta(cgroup_first, cgroup_last, cgroup_peaks),
              "per_process_metrics_scope": "only identified session.json roles; omits other guest daemons and children",
              "per_process_window_deltas": resource_deltas,
              "frames": tracker.summary(), "store": cache_identity(last_session),
              "final_session_state": ("observed" if _read_json(state_dir / "session.json") else
                                       "removed_or_unavailable_after_last_sample"),
              "writer": writer_summary(state_dir, last_session),
              "jsonl_path": str(output), "jsonl_max_bytes": args.max_output_bytes}
    if profile_enabled:
        result["boot90_profile"] = {"jsonl_path": str(output.with_name(output.stem + ".boot90-profile.jsonl")),
                                    "max_bytes": 16 * 1024 * 1024,
                                    "sample_interval_s": profile_interval_s,
                                    "sample_interval_note": "requested minimum; actual intervals follow collector sampling",
                                    "mapping": "PID starttime verified; cmdline/comm discovery with exec registration API available"}
    if boot_metrics if boot_metrics is not None else getattr(args, "boot_metrics", False):
        result["boot_milestones"] = build_boot_milestones(
            t0_ns=args.launch_monotonic_ns,
            state_dir=state_dir,
            session=last_session,
            tracker=tracker,
            first_connected_window=first_connected_window,
            interval_s=args.interval_s,
        )
    summary_path = output.with_suffix(output.suffix + ".summary.json")
    with summary_path.open("x") as sink:
        json.dump(result, sink, indent=2, sort_keys=True)
        sink.write("\n")
    return result


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--state-dir", required=True)
    result.add_argument("--panel-url", required=True)
    result.add_argument("--out", required=True)
    result.add_argument("--run-id", required=True)
    result.add_argument("--arm", required=True, choices=("private", "async-cold", "async-warm"))
    result.add_argument("--launch-monotonic-ns", required=True, type=int)
    result.add_argument("--duration-s", type=float, default=240)
    result.add_argument("--interval-s", type=float, default=1)
    result.add_argument("--http-timeout-s", type=float, default=.5)
    result.add_argument("--max-output-bytes", type=int, default=MAX_JSONL)
    result.add_argument("--cgroup-root", default="/sys/fs/cgroup")
    result.add_argument("--boot-metrics", action="store_true",
                        help="Record boot_milestones in summary JSON")
    result.add_argument("--boot90-profile", action="store_true",
                        help="sample selected process threads and cgroup counters to a bounded JSONL sidecar")
    result.add_argument("--boot90-profile-interval-s", type=float, default=1.0,
                        help="minimum profile sampling interval in seconds (1–10; default 1)")
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    if (not 1 <= args.duration_s <= 3600 or not .1 <= args.interval_s <= 10 or
            not .05 <= args.http_timeout_s <= 5 or not 4096 <= args.max_output_bytes <= MAX_JSONL or
            not 1 <= args.boot90_profile_interval_s <= 10):
        parser().error("duration, interval, timeout, or output bound is outside the supported range")
    if args.launch_monotonic_ns <= 0:
        parser().error("launch monotonic timestamp must be positive")
    class _StopFlag:
        def __init__(self):
            self._stopped = False

        def set(self):
            self._stopped = True

        def is_set(self):
            return self._stopped

        def wait(self, timeout):
            end_t = time.monotonic() + max(0.0, timeout)
            while not self._stopped:
                rem = end_t - time.monotonic()
                if rem <= 0:
                    break
                time.sleep(min(0.05, rem))

    stopped = _StopFlag()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    try:
        collect(args, stopped)
        return 0
    except Exception as error:
        print(f"collector failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
