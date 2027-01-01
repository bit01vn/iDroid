#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Interleaved same-workload comparison of the existing and fused PIC paths."""
from __future__ import annotations
import argparse, hashlib, json, statistics, subprocess, tempfile, time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TEST = Path(__file__).resolve().parent
QEMU = ROOT / "build/host-kernel-tools/qemu-native-o3-build/qemu-aarch64"
QEMU_SHA256 = "fc15fabd587d2c9a62f6048c7683cc5187a2c05fdb089add73a8d9238477f080"
TARGETS, CAPACITIES = (1, 2, 4, 6, 16), (1, 2, 4, 6)

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def run_json(command: list[str], timeout: int = 120) -> dict:
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True, timeout=timeout)
    lines = [line for line in done.stdout.splitlines() if line.strip()]
    if len(lines) != 1: raise RuntimeError(f"expected one JSON line from {command}: {done.stdout!r}")
    return json.loads(lines[0])

def summary(records: list[dict], field: str) -> dict:
    values = [float(row[field]) for row in records]
    return {"samples": values, "median": statistics.median(values), "min": min(values),
            "max": max(values), "population_variance": statistics.pvariance(values)}

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iters", type=int, default=1_000_000)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--json-out", type=Path, required=True)
    args = parser.parse_args()
    if args.iters < 1 or args.repeats < 1: parser.error("iterations/repeats must be positive")
    if not QEMU.is_file() or sha(QEMU) != QEMU_SHA256: parser.error("pinned QEMU Y missing/hash mismatch")
    started_utc, started_mono = datetime.now(timezone.utc).isoformat(), time.monotonic_ns()
    names = ("baseline", "workload", "auto", "fused", "lifter")
    sources = {name: TEST / ("indirect_pic_" + name + ".c") for name in names if name != "lifter"}
    sources["baseline"] = TEST / "indirect_pic_baseline.c"
    sources["workload"] = TEST / "indirect_pic_workload.c"
    sources["lifter"] = TEST / "a64_trace_lifter.c"
    with tempfile.TemporaryDirectory(prefix="indirect-pic-fused-bench-") as temp:
        out = Path(temp)
        bins = {name: out / name for name in ("native", "guest", "control", "fused")}
        flags = ["-O2", "-Wall", "-Wextra", "-Werror"]
        subprocess.run(["gcc", *flags, str(sources["baseline"]), str(sources["workload"]), "-o", str(bins["native"])], cwd=ROOT, check=True)
        subprocess.run(["aarch64-linux-gnu-gcc", *flags, "-static", str(sources["baseline"]), str(sources["workload"]), "-o", str(bins["guest"])], cwd=ROOT, check=True)
        for name in ("control", "fused"):
            csrc = TEST / ("indirect_pic_auto.c" if name == "control" else "indirect_pic_fused.c")
            subprocess.run(["gcc", *flags, str(csrc), str(sources["workload"]), str(sources["lifter"]), "-o", str(bins[name])], cwd=ROOT, check=True)

        data: dict[tuple[int, int], dict[str, list[dict]]] = {}
        order_log = []
        for target_count in TARGETS:
            for capacity in CAPACITIES:
                group = {backend: [] for backend in ("native", "qemu_y", "control", "fused")}
                for repeat in range(args.repeats):
                    order = ("native", "qemu_y", "control", "fused")
                    if repeat % 2: order = tuple(reversed(order))
                    for backend in order:
                        if backend == "native": cmd = [str(bins["native"]), str(target_count), str(args.iters)]
                        elif backend == "qemu_y": cmd = [str(QEMU), str(bins["guest"]), str(target_count), str(args.iters)]
                        else: cmd = [str(bins[backend]), str(target_count), str(capacity), str(args.iters)]
                        group[backend].append(run_json(cmd))
                        order_log.append([target_count, capacity, repeat, backend])
                data[(target_count, capacity)] = group
        rows = []
        for (target_count, capacity), group in data.items():
            checksum = group["native"][0]["checksum"]
            for backend, records in group.items():
                if any(r["checksum"] != checksum for r in records):
                    raise RuntimeError(f"checksum mismatch for {target_count}/{capacity}/{backend}")
            control, fused = group["control"][0], group["fused"][0]
            for item in (control, fused):
                if item["call_side_exits"] != args.iters or item["return_side_exits"] != args.iters:
                    raise RuntimeError(f"side exit accounting mismatch for {target_count}/{capacity}")
                if item["cache_hits"] + item["cache_misses"] != args.iters:
                    raise RuntimeError(f"cache accounting mismatch for {target_count}/{capacity}")
            if fused["host_to_jit_entries"] != args.iters:
                raise RuntimeError(f"fused crossing accounting mismatch for {target_count}/{capacity}")
            rows.append({
                "targets": target_count, "capacity": capacity, "iterations": args.iters,
                "checksum": checksum,
                **{backend + "_wall_s": summary(records, "wall_s") for backend, records in group.items()},
                "control_dispatch_s": summary(group["control"], "dispatch_s"),
                "fused_dispatch_s": summary(group["fused"], "dispatch_s"),
                "qemu_y_over_fused": statistics.median(r["wall_s"] for r in group["qemu_y"]) /
                                     statistics.median(r["wall_s"] for r in group["fused"]),
                "control_over_fused": statistics.median(r["wall_s"] for r in group["control"]) /
                                      statistics.median(r["wall_s"] for r in group["fused"]),
                "control_host_jit_crossings": args.iters * 2,
                "control_host_to_jit_entries": args.iters * 2,
                "fused_host_to_jit_entries": fused["host_to_jit_entries"],
                "fused_fallback_calls": fused["fallback_calls"],
                "fused_guard_rejects": fused["guard_rejects"],
                "fused_code_bytes": fused["code_bytes"],
                "fused_resident_code_bytes": fused["resident_code_bytes"],
            })
        tracked = [TEST / p for p in (
            "bench_indirect_pic_fused.py", "test_indirect_pic_fused.py", "indirect_pic_fused.c",
            "indirect_pic_auto.c", "indirect_pic_baseline.c", "indirect_pic_workload.c",
            "indirect_pic_workload.h", "a64_trace_lifter.c", "a64_trace_lifter.h")]
        report = {
            "started_utc": started_utc, "ended_utc": datetime.now(timezone.utc).isoformat(),
            "start_monotonic_ns": started_mono, "end_monotonic_ns": time.monotonic_ns(),
            "compiler": subprocess.run(["gcc", "--version"], capture_output=True, text=True,
                                        check=True).stdout.splitlines()[0],
            "compiler_flags": "gcc -O2 -Wall -Wextra -Werror; cross GCC adds -static",
            "qemu_y_sha256": sha(QEMU),
            "source_sha256": {p.name: sha(p) for p in tracked},
            "binary_sha256": {name: sha(path) for name, path in bins.items()},
            "iterations": args.iters, "repeats": args.repeats,
            "sampling_protocol": "native/QEMU Y/control/fused adjacent per target/capacity; reverse backend order on alternate repeats",
            "workload_scope": "same deterministic selector and C workload; QEMU translates the C loop, control/fused run it natively and execute decoded BLR plus target ADD/RET traces",
            "fused_mechanism": "BLR trace tail transfers to generated dispatcher; dispatcher validates BLR exit and LR, compares decoded target PCs, invokes decoded target trace or checked decoder fallback; RET returns to original caller",
            "command_order": order_log, "rows": rows,
        }
        rendered = json.dumps(report, indent=2, sort_keys=True)
        print(rendered)
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
