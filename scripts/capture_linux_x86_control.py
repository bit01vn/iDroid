#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Capture a bounded, read-only Linux x86 control manifest."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

REPOSITORY = Path(__file__).resolve().parents[1]


class IdentityError(RuntimeError):
    pass


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def identity(pid: int, proc_root: Path = Path("/proc")) -> str | None:
    try:
        fields = (proc_root / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
        if fields[0] in ("Z", "X"):
            return None
        boot = (proc_root / "sys/kernel/random/boot_id").read_text().strip()
        return f"{boot}:{fields[19]}"
    except (OSError, IndexError):
        return None


def check_identity(role: str, record: dict, proc_root: Path) -> tuple[str, str | None]:
    pid, expected = record.get("pid"), record.get("start")
    if not isinstance(pid, int) or pid <= 1 or not isinstance(expected, str):
        return "unavailable", "session metadata lacks pid/start identity"
    actual = identity(pid, proc_root)
    if actual is None:
        return "unavailable", "proc identity unavailable"
    if actual != expected:
        raise IdentityError(f"{role} PID identity changed or was reused")
    return "verified", None


def hash_argv_payload(argv: list[str], basename: str, *, label: str) -> dict:
    path = next((Path(arg) for arg in argv
                 if arg.startswith("/") and Path(arg).name == basename), None)
    if path is None:
        return {"status": "unknown", "reason": f"{label} path absent from argv"}
    try:
        return {"status": "observed", "path": str(path), "sha256": digest(path)}
    except OSError as error:
        return {"status": "unknown", "path": str(path), "reason": str(error)}


def mapped_library(pid: int, proc_root: Path) -> dict:
    try:
        lines = (proc_root / str(pid) / "maps").read_text().splitlines()
    except OSError as error:
        return {"status": "unknown", "reason": f"maps unavailable: {error}"}
    for line in lines:
        fields = line.split(maxsplit=5)
        if len(fields) < 6 or not fields[5].endswith("/libreims_vgpu.so"):
            continue
        path = Path(fields[5])
        try:
            st = path.stat()
            dev_major, dev_minor = (int(part, 16) for part in fields[3].split(":"))
            if (os.major(st.st_dev), os.minor(st.st_dev), st.st_ino) != (
                    dev_major, dev_minor, int(fields[4])):
                return {"status": "unknown", "path": str(path),
                        "reason": "mapped inode differs from current path"}
            return {"status": "observed", "path": str(path), "sha256": digest(path),
                    "size_bytes": st.st_size, "mtime_ns": st.st_mtime_ns,
                    "device": fields[3], "inode": st.st_ino}
        except (OSError, ValueError) as error:
            return {"status": "unknown", "path": str(path), "reason": str(error)}
    return {"status": "unknown", "reason": "libreims_vgpu.so absent from maps"}


def capture_process(role: str, record: dict, proc_root: Path = Path("/proc")) -> dict:
    state, reason = check_identity(role, record, proc_root)
    result = {"pid": record.get("pid"), "expected_identity": record.get("start"),
              "identity_status": state, "reason": reason}
    if state != "verified":
        return result
    pid = record["pid"]
    base = proc_root / str(pid)
    try:
        argv = [item.decode("utf-8", "replace") for item in
                (base / "cmdline").read_bytes().split(b"\0") if item]
        executable = os.readlink(base / "exe")
        executable_hash = digest(base / "exe")
        allowed = next((line.split(":", 1)[1].strip() for line in
                        (base / "status").read_text().splitlines()
                        if line.startswith("Cpus_allowed_list:")), None)
    except OSError as error:
        result.update(identity_status="unknown", reason=f"proc command unavailable: {error}")
        return result
    result.update(argv=argv, executable=executable, executable_sha256=executable_hash,
                  cpu_affinity_list=allowed or {"unknown": "proc status field absent"})
    if role == "ikernel":
        result["payload"] = hash_argv_payload(argv, "ikernel", label="ikernel payload")
    if role == "gpu-host":
        result["mapped_reims_vgpu"] = mapped_library(pid, proc_root)
    if role == "web-panel":
        result["panel_source_on_disk"] = hash_argv_payload(
            argv, "web-panel.py", label="panel source")
        result["panel_source_on_disk"]["loaded_source_proof"] = False
    return result


def git_snapshot(repository: Path) -> dict:
    def run(*args: str) -> bytes:
        return subprocess.run(["git", "-C", str(repository), *args], check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    try:
        status = run("status", "--porcelain=v1", "-z")
        diff = run("diff", "HEAD", "--binary")
        staged = run("diff", "--cached", "--binary")
        return {"head": run("rev-parse", "HEAD").decode().strip(),
                "branch": run("branch", "--show-current").decode().strip() or None,
                "status_entry_count": len([x for x in status.split(b"\0") if x]),
                "status_sha256": hashlib.sha256(status).hexdigest(),
                "tracked_diff_sha256": hashlib.sha256(diff).hexdigest(),
                "staged_diff_sha256": hashlib.sha256(staged).hexdigest()}
    except (OSError, subprocess.SubprocessError) as error:
        return {"status": "unknown", "reason": str(error)}


def host_snapshot() -> dict:
    try:
        model = next((line.split(":", 1)[1].strip() for line in
                      Path("/proc/cpuinfo").read_text().splitlines()
                      if line.lower().startswith(("model name", "hardware"))), None)
    except OSError:
        model = None
    def read(path: str, reason: str) -> str | dict:
        try:
            return Path(path).read_text().strip()
        except OSError as error:
            return {"unknown": reason, "detail": str(error)}
    governor = read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor",
                    "cpufreq governor unavailable")
    thermal = read("/sys/class/thermal/thermal_zone0/temp", "thermal zone unavailable")
    aslr = read("/proc/sys/kernel/randomize_va_space", "ASLR setting unavailable")
    return {"platform": platform.platform(),
            "cpu_model": model or {"unknown": "cpu model unavailable"},
            "cpu0_governor": governor,
            "aslr_randomize_va_space": int(aslr) if isinstance(aslr, str) and aslr.isdigit()
            else aslr,
            "thermal_zone0_millicelsius": int(thermal) if isinstance(thermal, str)
            and thermal.isdigit() else thermal}


def panel_metrics(url: str | None) -> dict:
    if not url:
        return {"status": "unknown", "reason": "panel URL not supplied",
                "encoder": {"unknown": "metrics unavailable"}}
    start = time.monotonic_ns()
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/metrics", timeout=2) as response:
            payload = json.loads(response.read(1024 * 1024))
        end = time.monotonic_ns()
        fields = ("connected", "stream_id", "connection_generation", "frames",
                  "dropped_frames", "encoder")
        return {"status": "observed", "source": url.rstrip("/") + "/api/metrics",
                "start_monotonic_ns": start, "end_monotonic_ns": end,
                **{key: payload.get(key, {"unknown": "field absent"}) for key in fields}}
    except Exception as error:
        return {"status": "unknown", "source": url.rstrip("/") + "/api/metrics",
                "start_monotonic_ns": start, "end_monotonic_ns": time.monotonic_ns(),
                "reason": str(error), "encoder": {"unknown": "metrics unavailable"}}


def session_status(state_dir: Path, repository: Path = REPOSITORY) -> dict:
    start = time.monotonic_ns()
    environment = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                   "HOME": str(Path.home()), "IDROID_X86_STATE": str(state_dir)}
    try:
        result = subprocess.run([str(repository / "scripts/idroid-x86"), "status"],
                                cwd=repository, env=environment, capture_output=True,
                                text=True, timeout=5, check=False)
        end = time.monotonic_ns()
        fields = {"shared_tb": "Shared TB:", "shared_tb_store": "Shared TB store:",
                  "translation_cache": "Translation cache:", "gpu_icd": "GPU Vulkan ICD:",
                  "gpu_host_p_cores": "GPU-host P-cores:", "panel_tcp": "Panel TCP:"}
        parsed = {}
        for key, prefix in fields.items():
            line = next((line.strip() for line in result.stdout.splitlines()
                         if line.strip().startswith(prefix)), None)
            parsed[key] = line[len(prefix):].strip() if line else {"unknown": "status field absent"}
        return {"status": "observed" if result.returncode == 0 else "error",
                "source": str(repository / "scripts/idroid-x86 status"),
                "start_monotonic_ns": start, "end_monotonic_ns": end,
                "returncode": result.returncode, "fields": parsed,
                "stdout_sha256": hashlib.sha256(result.stdout.encode()).hexdigest()}
    except (OSError, subprocess.SubprocessError) as error:
        return {"status": "unknown", "source": str(repository / "scripts/idroid-x86 status"),
                "start_monotonic_ns": start, "end_monotonic_ns": time.monotonic_ns(),
                "reason": str(error)}


def capture(state_dir: Path, repository: Path = REPOSITORY,
            proc_root: Path = Path("/proc"), panel_url: str | None = None) -> dict:
    state = json.loads((state_dir / "session.json").read_text())
    if not isinstance(state, dict):
        raise ValueError("session.json is not an object")
    start_ns = time.monotonic_ns()
    processes = {}
    for role, record in state.items():
        if isinstance(record, dict) and "pid" in record:
            processes[role] = capture_process(role, record, proc_root)
    git = git_snapshot(repository)
    status = session_status(state_dir, repository)
    panel = panel_metrics(panel_url)
    for role, record in state.items():
        if isinstance(record, dict) and "pid" in record:
            state_now, reason = check_identity(role, record, proc_root)
            if state_now == "unavailable":
                processes.setdefault(role, {}).update(identity_status="unknown", reason=reason)
    host = host_snapshot()
    end_ns = time.monotonic_ns()
    result = {"schema": "linux_x86_control_manifest.v1",
              "captured_utc": datetime.now(timezone.utc).isoformat(),
              "window_monotonic_ns": {"start": start_ns, "end": end_ns},
              "session_metadata_path": str(state_dir / "session.json"),
              "processes": processes, "git": git, "host": host,
              "session_status": status, "panel_http": panel,
              "unmeasured": {key: {"unknown": "not exposed by local host status or panel metrics"}
                             for key in ("renderer_detail", "panel_resolution", "image_quality",
                                         "refresh_rate", "browser_identity")},
              "limitations": ["panel_source_on_disk does not prove loaded Python source",
                              "no firmware or guest data was inspected"]}
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--panel-url", help="optional local web-panel base URL")
    args = parser.parse_args()
    try:
        result = capture(args.state_dir, panel_url=args.panel_url)
        with args.out.open("x", encoding="utf-8") as output:
            json.dump(result, output, indent=2, sort_keys=True)
            output.write("\n")
    except (OSError, ValueError, IdentityError) as error:
        print(f"capture_linux_x86_control: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
