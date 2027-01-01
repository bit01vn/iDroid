#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Firmware-free direct-chain and plugin fork/thread checks for F1.6.

The fixture checks known-count TB profiling, nested/worker/multiple fork plus
child-pthread behavior, and the optional QEMU child postfork callback. Core files
are disabled and each subprocess is bounded to five seconds.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import resource
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DISABLED = ROOT / "build/host-kernel-tools/qemu-native-o3-build/qemu-aarch64"
DEFAULT_ENABLED = ROOT / "build/phase-f1.6-fork/qemu-plugin-build/qemu-aarch64"
DEFAULT_PLUGIN = ROOT / "build/phase-f1.6/f1_6_tb_profile.so"
DEFAULT_QEMU_SOURCE = ROOT / "build/phase-f1.6-fork/qemu-src"
DEFAULT_OUT = ROOT / "build/phase-f1.6-fork/fork-validation"
FIXTURE = ROOT / "tests/host/linux_x86/f1_6_plugin_fixture.c"


def no_core() -> None:
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def run(cmd: list[str], timeout: float = 5.0) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              preexec_fn=no_core, check=False)
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return subprocess.CompletedProcess(cmd, 124, stdout, stderr + "\nfixture timeout")


def compile_fixture(out: Path) -> None:
    cmd = ["aarch64-linux-gnu-gcc", "-O2", "-static", "-pthread", "-Wall", "-Wextra", "-Werror",
           str(FIXTURE), "-o", str(out)]
    result = run(cmd)
    if result.returncode != 0:
        raise RuntimeError(f"fixture compile failed: {result.stderr}")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu-disabled", type=Path, default=DEFAULT_DISABLED)
    parser.add_argument("--qemu-enabled", type=Path, default=DEFAULT_ENABLED)
    parser.add_argument("--plugin", type=Path, default=DEFAULT_PLUGIN)
    parser.add_argument("--qemu-source", type=Path, default=DEFAULT_QEMU_SOURCE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    if not all(p.is_file() for p in (args.qemu_disabled, args.qemu_enabled, args.plugin)):
        print("missing QEMU/plugin artifact", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    run_dir = args.out / f"run-{os.getpid()}-{time.time_ns()}"
    run_dir.mkdir()
    utc_start = datetime.now(timezone.utc).isoformat()
    monotonic_start_ns = time.monotonic_ns()
    fixture = run_dir / "f1_6_plugin_fixture_a64"
    compile_fixture(fixture)

    disabled_chain = run([str(args.qemu_disabled), str(fixture), "--chain-only"])
    if disabled_chain.returncode != 0:
        print(f"plugin-disabled chain control failed rc={disabled_chain.returncode}: {disabled_chain.stderr}", file=sys.stderr)
        return 1
    marker = re.search(r"F1_6_CHAIN expected_a=(\d+) expected_b=(\d+) result=(\d+) pc_a=(0x[0-9a-fA-F]+) pc_b=(0x[0-9a-fA-F]+)", disabled_chain.stdout)
    if not marker:
        print("chain control marker missing", file=sys.stderr)
        return 1
    expected_a, expected_b, result = map(int, marker.group(1, 2, 3))
    pc_a, pc_b = marker.group(4).lower(), marker.group(5).lower()
    if (expected_a, expected_b, result) != (9999, 9999, 9999):
        print(f"fixture control mismatch: {marker.group(0)}", file=sys.stderr)
        return 1

    profile_template = run_dir / "chain.jsonl"
    enabled_chain = run([
        str(args.qemu_enabled), "-plugin",
        f"{args.plugin},out={profile_template},window=chain",
        str(fixture), "--chain-only",
    ])
    if enabled_chain.returncode != 0:
        print(f"plugin-enabled chain failed rc={enabled_chain.returncode}: {enabled_chain.stderr}", file=sys.stderr)
        return 1
    profiles = list(run_dir.glob("chain.jsonl.*"))
    profiles = [p for p in profiles if not p.name.endswith(".partial")]
    if len(profiles) != 1:
        print(f"expected one finalized chain profile, found {len(profiles)}", file=sys.stderr)
        return 1
    records = [json.loads(line) for line in profiles[0].read_text(encoding="utf-8").splitlines()]
    tb_counts: dict[str, int] = {}
    for row in records:
        if row.get("type") == "tb":
            tb_counts[row["pc"].lower()] = tb_counts.get(row["pc"].lower(), 0) + int(row["executions"])
    if tb_counts.get(pc_a) != expected_a or tb_counts.get(pc_b) != expected_b:
        print(f"direct-chain counts mismatch: expected {pc_a}={expected_a} {pc_b}={expected_b}; got {pc_a}={tb_counts.get(pc_a)} {pc_b}={tb_counts.get(pc_b)}", file=sys.stderr)
        return 1

    disabled_fork = run([str(args.qemu_disabled), str(fixture)])
    plugin_fork = run([
        str(args.qemu_enabled), "-plugin",
        f"{args.plugin},out={run_dir / 'fork.jsonl'},window=fork",
        str(fixture),
    ])
    postfork_source = run_dir / "postfork_probe.c"
    postfork_plugin = run_dir / "postfork_probe.so"
    postfork_source.write_text(r'''// SPDX-License-Identifier: GPL-3.0-or-later
#include <stdio.h>
#include <unistd.h>
#include <qemu/qemu-plugin.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;
static volatile int initialized[64];

static void vcpu_init(qemu_plugin_id_t id, unsigned int vcpu)
{
    (void)id;
    if (vcpu < 64) {
        initialized[vcpu] = 1;
    }
}

static void child_postfork(qemu_plugin_id_t id, unsigned int vcpu)
{
    char marker[96];
    int seen = vcpu < 64 && initialized[vcpu];
    int size;
    ssize_t written;
    (void)id;
    size = snprintf(marker, sizeof(marker),
                    "F1_6_POSTFORK_CALLBACK_OK index_seen=%d\n", seen);
    if (size > 0) {
        written = write(STDERR_FILENO, marker, (size_t)size);
        (void)written;
    }
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id,
                                            const qemu_info_t *info,
                                            int argc, char **argv)
{
    (void)info;
    (void)argc;
    (void)argv;
    qemu_plugin_register_vcpu_init_cb(id, vcpu_init);
    qemu_plugin_register_vcpu_postfork_cb(id, child_postfork);
    return 0;
}
''', encoding="utf-8")
    pkg = run(["pkg-config", "--cflags", "glib-2.0"])
    if pkg.returncode != 0:
        print(f"pkg-config glib-2.0 failed: {pkg.stderr}", file=sys.stderr)
        return 1
    build_plugin = run(["cc", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror",
                        "-I", str(args.qemu_source / "include"), *pkg.stdout.split(),
                        str(postfork_source), "-o", str(postfork_plugin)])
    if build_plugin.returncode != 0:
        print(f"postfork probe compile failed: {build_plugin.stderr}", file=sys.stderr)
        return 1
    postfork_run = run([str(args.qemu_enabled), "-plugin", str(postfork_plugin), str(fixture)])
    postfork_lines = [line for line in postfork_run.stderr.splitlines()
                      if line.startswith("F1_6_POSTFORK_CALLBACK_OK")]
    postfork_callbacks = len(postfork_lines)
    postfork_status = {
        "returncode": postfork_run.returncode,
        "callbacks": postfork_callbacks,
        "expected_callbacks": 6,
        "all_surviving_indices_were_initialized": all(
            line.endswith("index_seen=1") for line in postfork_lines
        ),
        "passed": postfork_run.returncode == 0 and postfork_callbacks == 6 and
                  all(line.endswith("index_seen=1") for line in postfork_lines),
        "stderr_tail": "\n".join(postfork_run.stderr.splitlines()[-8:]),
    }
    fork_status = {
        "plugin_disabled_rc": disabled_fork.returncode,
        "plugin_disabled_ok": all(marker in disabled_fork.stdout for marker in ("F1_6_CHILD_THREAD_OK label=primary", "F1_6_CHILD_THREAD_OK label=nested", "F1_6_CHILD_THREAD_OK label=worker", "F1_6_CHILD_THREAD_OK label=multiple-0", "F1_6_CHILD_THREAD_OK label=multiple-1", "F1_6_CHILD_THREAD_OK label=multiple-2", "F1_6_PARENT_OK")),
        "plugin_enabled_rc": plugin_fork.returncode,
        "plugin_enabled_ok": all(marker in plugin_fork.stdout for marker in ("F1_6_CHILD_THREAD_OK label=primary", "F1_6_CHILD_THREAD_OK label=nested", "F1_6_CHILD_THREAD_OK label=worker", "F1_6_CHILD_THREAD_OK label=multiple-0", "F1_6_CHILD_THREAD_OK label=multiple-1", "F1_6_CHILD_THREAD_OK label=multiple-2", "F1_6_PARENT_OK")),
        "plugin_enabled_assertion_text": "plugins/core.c" in plugin_fork.stderr or "assertion failed" in plugin_fork.stderr,
        "plugin_enabled_stdout": plugin_fork.stdout.strip(),
        "plugin_enabled_stderr_tail": "\n".join(plugin_fork.stderr.splitlines()[-8:]),
        "plugin_enabled_fork_state_isolation": "F1.6 profiler module does not yet register the postfork reset callback; QEMU scoreboards remain inherited",
    }
    if disabled_fork.returncode != 0:
        print(f"plugin-disabled fork/thread control failed rc={disabled_fork.returncode}: {disabled_fork.stderr}", file=sys.stderr)
        return 1
    if fork_status["plugin_enabled_rc"] == 0 and fork_status["plugin_enabled_ok"]:
        fork_status["gate"] = "PASS: child thread completed; forked profile counters still not isolated"
    elif fork_status["plugin_enabled_assertion_text"] or fork_status["plugin_enabled_rc"] < 0:
        fork_status["gate"] = "FAIL: plugin fork/thread failure reproduced"
    else:
        fork_status["gate"] = "BLOCKED: plugin fork/thread did not complete cleanly"
    report = {
        "schema": 1,
        "firmware_free": True,
        "provenance": {
            "utc_start": utc_start,
            "monotonic_start_ns": monotonic_start_ns,
            "utc_end": datetime.now(timezone.utc).isoformat(),
            "monotonic_end_ns": time.monotonic_ns(),
            "qemu_disabled_sha256": sha256(args.qemu_disabled),
            "qemu_enabled_sha256": sha256(args.qemu_enabled),
            "plugin_sha256": sha256(args.plugin),
            "postfork_probe_sha256": sha256(postfork_plugin),
            "postfork_probe_source_sha256": sha256(postfork_source),
            "fixture_sha256": sha256(fixture),
            "commands": {
                "disabled_chain": [str(args.qemu_disabled), str(fixture), "--chain-only"],
                "enabled_chain": [str(args.qemu_enabled), "-plugin", f"{args.plugin},out={profile_template},window=chain", str(fixture), "--chain-only"],
                "disabled_fork_thread": [str(args.qemu_disabled), str(fixture)],
                "enabled_fork_thread": [str(args.qemu_enabled), "-plugin", f"{args.plugin},out={run_dir / 'fork.jsonl'},window=fork", str(fixture)],
                "postfork_callback_probe": [str(args.qemu_enabled), "-plugin", str(postfork_plugin), str(fixture)],
            },
            "output_directory": str(run_dir),
        },
        "direct_chain": {
            "status": "pass",
            "expected_tb_entries": {pc_a: expected_a, pc_b: expected_b},
            "observed_tb_entries": {pc_a: tb_counts.get(pc_a, 0), pc_b: tb_counts.get(pc_b, 0)},
            "meaning": "two explicitly labelled branch-loop TBs executed at known counts through QEMU plugin TB-entry counters",
        },
        "fork_then_child_pthread": fork_status,
        "postfork_callback": postfork_status,
    }
    output = run_dir / "result.json"
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    if not fork_status["plugin_disabled_ok"]:
        return 1
    if fork_status["gate"].startswith("FAIL"):
        return 2
    if fork_status["gate"].startswith("BLOCKED"):
        return 3
    if not postfork_status["passed"]:
        return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
