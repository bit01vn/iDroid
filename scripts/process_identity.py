# SPDX-License-Identifier: GPL-3.0-or-later
"""Process identity snapshotting and transition classification via /proc."""
from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class ProcessIdentity:
    """Immutable snapshot of a process's identity at a point in time."""

    pid: int | None
    start_time: str | None
    exe: str | None
    boot_id: str | None
    status: str
    reason: str | None = None


def _unknown_identity(pid: int | None, reason: str, boot_id: str | None = None) -> ProcessIdentity:
    return ProcessIdentity(
        pid=pid,
        start_time=None,
        exe=None,
        boot_id=boot_id,
        status="unknown",
        reason=reason,
    )


def _read_boot_id(proc_root: Path) -> str | None:
    try:
        return (proc_root / "sys" / "kernel" / "random" / "boot_id").read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _parse_stat(stat_text: str) -> tuple[str, str]:
    """Return (state, starttime) from /proc/<pid>/stat text."""
    rparen = stat_text.rfind(")")
    if rparen == -1:
        raise ValueError("malformed stat: missing ')'")
    fields = stat_text[rparen + 1 :].split()
    if len(fields) <= 19:
        raise ValueError("malformed stat: too few fields")
    return fields[0], fields[19]


def snapshot_process(pid: int | None, proc_root: Path = Path("/proc")) -> ProcessIdentity:
    """Capture ProcessIdentity for pid under proc_root without raising on missing/exited processes."""
    if pid is None:
        return _unknown_identity(None, "missing_pid")

    boot_id = _read_boot_id(proc_root)
    if boot_id is None:
        return _unknown_identity(pid, "boot_id_unreadable")

    proc_dir = proc_root / str(pid)
    try:
        stat_text = (proc_dir / "stat").read_text(encoding="utf-8")
        state, start_time = _parse_stat(stat_text)
    except (OSError, ValueError) as exc:
        return _unknown_identity(pid, f"stat_unavailable: {exc}", boot_id=boot_id)

    if state in ("Z", "X"):
        return _unknown_identity(pid, f"process_state_{state}", boot_id=boot_id)

    try:
        exe = os.readlink(proc_dir / "exe")
    except OSError as exc:
        return _unknown_identity(pid, f"exe_unreadable: {exc}", boot_id=boot_id)

    return ProcessIdentity(
        pid=pid,
        start_time=start_time,
        exe=exe,
        boot_id=boot_id,
        status="ok",
        reason=None,
    )


def classify_transition(before: ProcessIdentity, after: ProcessIdentity) -> str:
    """Classify whether a process was 'resumed', 'new', or 'unknown' across two snapshots."""
    if before.status != "ok" or after.status != "ok":
        return "unknown"
    if (
        before.pid == after.pid
        and before.start_time == after.start_time
        and before.boot_id == after.boot_id
        and before.exe == after.exe
    ):
        return "resumed"
    return "new"


def snapshot_roles(
    pids_by_role: dict[str, int | None],
    proc_root: Path = Path("/proc"),
) -> dict[str, ProcessIdentity]:
    """Snapshot process identities for a mapping of role name to PID."""
    return {role: snapshot_process(pid, proc_root=proc_root) for role, pid in pids_by_role.items()}


def classify_role_transitions(
    before: dict[str, ProcessIdentity],
    after: dict[str, ProcessIdentity],
) -> dict[str, str]:
    """Classify transitions for every role present in before or after."""
    roles = sorted(set(before) | set(after))
    missing = _unknown_identity(None, "missing_role")
    return {
        role: classify_transition(before.get(role, missing), after.get(role, missing))
        for role in roles
    }
