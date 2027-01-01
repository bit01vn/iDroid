#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare identical polymorphic indirect-call workloads on x86, QEMU Y, and the lifter PIC."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TEST_DIR = Path(__file__).resolve().parent
QEMU = ROOT / "build/host-kernel-tools/qemu-native-o3-build/qemu-aarch64"
QEMU_SHA256 = "fc15fabd587d2c9a62f6048c7683cc5187a2c05fdb089add73a8d9238477f080"
TARGET_COUNTS = (1, 2, 4, 6, 16)
CAPACITIES = (1, 2, 4, 6)


def compile_binaries(directory: Path) -> tuple[Path, Path, Path]:
    native = directory / "indirect_pic_native"
    guest = directory / "indirect_pic_guest"
    auto = directory / "indirect_pic_auto"
    shared = str(TEST_DIR / "indirect_pic_workload.c")
    subprocess.run(
        ["gcc", "-O2", "-Wall", "-Wextra", "-Werror", str(TEST_DIR / "indirect_pic_baseline.c"),
         shared, "-o", str(native)], check=True, cwd=ROOT,
    )
    subprocess.run(
        ["aarch64-linux-gnu-gcc", "-O2", "-static", "-Wall", "-Wextra", "-Werror",
         str(TEST_DIR / "indirect_pic_baseline.c"), shared, "-o", str(guest)], check=True, cwd=ROOT,
    )
    subprocess.run(
        ["gcc", "-O2", "-Wall", "-Wextra", "-Werror", str(TEST_DIR / "indirect_pic_auto.c"),
         shared, str(TEST_DIR / "a64_trace_lifter.c"), "-o", str(auto)], check=True, cwd=ROOT,
    )
    return native, guest, auto


def run_json(command: list[str], timeout: int = 60) -> dict:
    result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=timeout, cwd=ROOT)
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    if len(lines) != 1:
        raise RuntimeError(f"HARNESS_FAILURE: expected one JSON record from {command}: {result.stdout!r}")
    return json.loads(lines[0])


def median_field(records: list[dict], key: str) -> float:
    return float(statistics.median(float(record[key]) for record in records))


def timing_summary(records: list[dict], key: str) -> dict:
    samples = [float(record[key]) for record in records]
    return {
        "samples": samples,
        "median": float(statistics.median(samples)),
        "min": min(samples),
        "max": max(samples),
        "population_variance": float(statistics.pvariance(samples)),
    }


def version_line(command: list[str]) -> str:
    result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=10, cwd=ROOT)
    return next((line.strip() for line in (result.stdout + result.stderr).splitlines() if line.strip()), "unknown")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iters", type=int, default=1_000_000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--targets", default=",".join(map(str, TARGET_COUNTS)))
    parser.add_argument("--capacities", default=",".join(map(str, CAPACITIES)))
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args()
    experiment_start_monotonic_ns = time.monotonic_ns()
    experiment_start_utc = datetime.now(timezone.utc).isoformat()
    if args.iters <= 0 or args.repeats <= 0:
        parser.error("--iters and --repeats must be positive")
    target_counts = tuple(int(value) for value in args.targets.split(","))
    capacities = tuple(int(value) for value in args.capacities.split(","))
    if any(value not in TARGET_COUNTS for value in target_counts):
        parser.error(f"--targets values must be in {TARGET_COUNTS}")
    if any(value not in CAPACITIES for value in capacities):
        parser.error(f"--capacities values must be in {CAPACITIES}")
    if not QEMU.is_file():
        parser.error(f"QEMU Y not found: {QEMU}")
    digest = hashlib.sha256(QEMU.read_bytes()).hexdigest()
    if digest != QEMU_SHA256:
        parser.error(f"QEMU Y hash mismatch: expected {QEMU_SHA256}, got {digest}")

    with tempfile.TemporaryDirectory(prefix="indirect-pic-") as temp:
        native, guest, auto = compile_binaries(Path(temp))
        source_names = [
            "bench_indirect_pic_auto.py", "test_indirect_pic_auto.py", "indirect_pic_auto.c",
            "indirect_pic_baseline.c", "indirect_pic_workload.c", "indirect_pic_workload.h",
            "a64_trace_lifter.c", "a64_trace_lifter.h",
        ]
        source_hashes = {
            name: hashlib.sha256((TEST_DIR / name).read_bytes()).hexdigest()
            for name in source_names
        }
        binary_hashes = {
            "native": hashlib.sha256(native.read_bytes()).hexdigest(),
            "qemu_guest": hashlib.sha256(guest.read_bytes()).hexdigest(),
            "automatic": hashlib.sha256(auto.read_bytes()).hexdigest(),
        }
        rows = []
        for targets in target_counts:
            native_runs = []
            qemu_runs = []
            auto_runs_by_capacity = {capacity: [] for capacity in capacities}
            # Keep backends adjacent in time. Reverse the backend order on alternate repeats
            # to reduce any fixed ordering bias while retaining every raw sample.
            for repeat in range(args.repeats):
                samples = {}
                order = ["native", "qemu"] + [f"auto:{capacity}" for capacity in capacities]
                if repeat % 2:
                    order.reverse()
                for backend in order:
                    if backend == "native":
                        samples[backend] = run_json([str(native), str(targets), str(args.iters)])
                    elif backend == "qemu":
                        samples[backend] = run_json(
                            [str(QEMU), str(guest), str(targets), str(args.iters)], timeout=120
                        )
                    else:
                        capacity = int(backend.split(":", 1)[1])
                        samples[backend] = run_json(
                            [str(auto), str(targets), str(capacity), str(args.iters)]
                        )
                native_runs.append(samples["native"])
                qemu_runs.append(samples["qemu"])
                for capacity in capacities:
                    auto_runs_by_capacity[capacity].append(samples[f"auto:{capacity}"])
            checksum = native_runs[0]["checksum"]
            if any(run["checksum"] != checksum for run in native_runs + qemu_runs):
                raise RuntimeError(f"MISMATCH: baseline checksum differs for targets={targets}")
            for capacity in capacities:
                auto_runs = auto_runs_by_capacity[capacity]
                if any(run["checksum"] != checksum for run in auto_runs):
                    raise RuntimeError(f"MISMATCH: automatic PIC checksum differs for targets={targets}, capacity={capacity}")
                reference = auto_runs[0]
                if reference["cache_hits"] + reference["cache_misses"] != args.iters:
                    raise RuntimeError(f"HARNESS_FAILURE: PIC hit/miss accounting incomplete for {targets}/{capacity}")
                if (reference["call_side_exits"] != args.iters or
                        reference["return_side_exits"] != args.iters or
                        reference["total_side_exits"] != args.iters * 2 or
                        reference["guard_rejects"] != 1):
                    raise RuntimeError(f"HARNESS_FAILURE: side-exit/guard accounting failed for {targets}/{capacity}")
                if reference["cache_misses"] != reference["fallback_calls"]:
                    raise RuntimeError(f"HARNESS_FAILURE: miss accounting failed for {targets}/{capacity}")
                if reference["fallback_instructions"] != reference["fallback_calls"] * 2:
                    raise RuntimeError(f"HARNESS_FAILURE: fallback instruction count failed for {targets}/{capacity}")
                for run in auto_runs[1:]:
                    for key in ("compiled_targets", "cache_hits", "cache_misses", "call_side_exits",
                                "return_side_exits", "total_side_exits", "fallback_calls",
                                "fallback_instructions", "guard_rejects", "code_bytes",
                                "guard_code_bytes_emitted", "resident_code_bytes", "peak_resident_code_bytes"):
                        if run[key] != reference[key]:
                            raise RuntimeError(f"HARNESS_FAILURE: nondeterministic counter {key} for {targets}/{capacity}")
                rows.append({
                    "targets": targets,
                    "capacity": capacity,
                    "iterations": args.iters,
                    "checksum": checksum,
                    "native_median_s": median_field(native_runs, "wall_s"),
                    "qemu_y_median_s": median_field(qemu_runs, "wall_s"),
                    "auto_total_median_s": median_field(auto_runs, "wall_s"),
                    "auto_dispatch_median_s": median_field(auto_runs, "dispatch_s"),
                    "auto_compile_median_ns": median_field(auto_runs, "compile_ns"),
                    "native_wall_s": timing_summary(native_runs, "wall_s"),
                    "qemu_y_wall_s": timing_summary(qemu_runs, "wall_s"),
                    "auto_total_wall_s": timing_summary(auto_runs, "wall_s"),
                    "auto_dispatch_diagnostic_s": timing_summary(auto_runs, "dispatch_s"),
                    "auto_compile_ns": timing_summary(auto_runs, "compile_ns"),
                    "compiled_targets": reference["compiled_targets"],
                    "code_bytes": reference["code_bytes"],
                    "target_code_bytes": reference["target_code_bytes"],
                    "guard_code_bytes_emitted": reference["guard_code_bytes_emitted"],
                    "guard_resident_code_bytes": reference["guard_resident_code_bytes"],
                    "resident_code_bytes": reference["resident_code_bytes"],
                    "peak_resident_code_bytes": reference["peak_resident_code_bytes"],
                    "cache_hits": reference["cache_hits"],
                    "cache_misses": reference["cache_misses"],
                    "call_side_exits": reference["call_side_exits"],
                    "return_side_exits": reference["return_side_exits"],
                    "total_side_exits": reference["total_side_exits"],
                    "fallback_calls": reference["fallback_calls"],
                    "fallback_instructions": reference["fallback_instructions"],
                    "guard_rejects": reference["guard_rejects"],
                })
        report = {
            "experiment_start_monotonic_ns": experiment_start_monotonic_ns,
            "experiment_end_monotonic_ns": time.monotonic_ns(),
            "experiment_start_utc": experiment_start_utc,
            "experiment_end_utc": datetime.now(timezone.utc).isoformat(),
            "compiler_versions": {
                "gcc": version_line(["gcc", "--version"]),
                "aarch64_linux_gcc": version_line(["aarch64-linux-gnu-gcc", "--version"]),
                "clang_sanitizer_smoke": version_line(["clang", "--version"]),
            },
            "qemu_y_sha256": digest,
            "source_sha256": source_hashes,
            "binary_sha256": binary_hashes,
            "compile_commands": [
                "gcc -O2 -Wall -Wextra -Werror indirect_pic_baseline.c indirect_pic_workload.c -o <native>",
                "aarch64-linux-gnu-gcc -O2 -static -Wall -Wextra -Werror indirect_pic_baseline.c indirect_pic_workload.c -o <qemu_guest>",
                "gcc -O2 -Wall -Wextra -Werror indirect_pic_auto.c indirect_pic_workload.c a64_trace_lifter.c -o <automatic>",
                "clang -O2 -std=gnu11 -Wall -Wextra -Werror -fsanitize=address,undefined ... (strict smoke)",
            ],
            "iterations": args.iters,
            "repeats": args.repeats,
            "sampling_protocol": (
                "per target diversity and repeat, run native, QEMU Y, and each automatic capacity in adjacent "
                "backend order; reverse the order on alternating repeats"
            ),
            "command_order": [
                "compile native baseline",
                "compile static AArch64 baseline",
                "compile automatic PIC host harness",
                "for each target count and repeat: native, QEMU Y, auto capacities 1/2/4/6; reverse on odd repeats",
            ],
            "workload_scope": (
                "semantic indirect-call workload: the C driver selects the same target IDs for all backends; "
                "the automatic backend runs a decoded BLR trace plus decoded target bodies through generated PIC guards"
            ),
            "automatic_dispatch": (
                "generated x86-64 guard chain compares GuestState.pc to compiled target PCs; misses call a "
                "bounds-checked ADD/RET decoder fallback; first-seen targets compile and add a guard"
            ),
            "side_exit_definition": "one per decoded BLR trace returning to the host PIC dispatcher",
            "return_exit_definition": "one per decoded target RET or checked fallback return to the host",
            "code_bytes_definition": (
                "code_bytes is cumulative emitted bytes across trace and every regenerated guard; "
                "resident/peak_resident are logical bytes, not mapped page capacity"
            ),
            "selection": "(i * 7 + (i >> 3) + 1) % target_count",
            "target_operation": "target id adds id+1 to x0 (uint64 wrap)",
            "normalizations": ["none; all three backends produce the same 64-bit checksum"],
            "rows": rows,
        }
        rendered = json.dumps(report, indent=2, sort_keys=True)
        print(rendered)
        if args.json_out:
            args.json_out.write_text(rendered + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
