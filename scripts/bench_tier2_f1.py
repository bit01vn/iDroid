#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reproducible F1.3 benchmark runner for Native, QEMU Y, Tier-2 PoC, and A64 Lifter."""

import argparse
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TEST_DIR = REPO_ROOT / "tests" / "host" / "linux_x86"
DEFAULT_QEMU = REPO_ROOT / "build" / "host-kernel-tools" / "qemu-native-o3-build" / "qemu-aarch64"
DEFAULT_OUT_DIR = REPO_ROOT / "build" / "bench-tier2-f1"

WALL_RE = re.compile(r"^([a-zA-Z0-9_]+)\s+wall=([0-9.]+)s")
CODE_BYTES_RE = re.compile(r"code_bytes=([0-9]+)")
COMPILE_US_RE = re.compile(r"compile_us=([0-9.]+)")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_cmd(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def compiler_version(cc: str) -> str:
    res = run_cmd([cc, "--version"])
    return res.stdout.splitlines()[0].strip() if res.stdout else "unknown"


def git_head() -> str:
    res = run_cmd(["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], check=False)
    return res.stdout.strip() if res.returncode == 0 else "unknown"


def binary_size_bytes(path: Path) -> int:
    return path.stat().st_size


def compile_targets(out_dir: Path) -> dict[str, dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    targets = [
        (
            "native_bench",
            "gcc",
            ["-O2", "-static", "-Wall", "-Wextra", "-Werror"],
            TEST_DIR / "arm64_dbt_bench.c",
            out_dir / "arm64_dbt_bench_x86",
        ),
        (
            "aarch64_bench",
            "aarch64-linux-gnu-gcc",
            ["-O2", "-static", "-Wall", "-Wextra", "-Werror"],
            TEST_DIR / "arm64_dbt_bench.c",
            out_dir / "arm64_dbt_bench_aarch64",
        ),
        (
            "tier2_poc",
            "gcc",
            ["-O2", "-Wall", "-Wextra"],
            TEST_DIR / "tier2_trace_poc.c",
            out_dir / "tier2_trace_poc",
        ),
        (
            "a64_lifter_poc",
            "gcc",
            ["-O2", "-Wall", "-Wextra", "-Werror"],
            [TEST_DIR / "a64_trace_lifter_poc.c", TEST_DIR / "a64_trace_lifter.c"],
            out_dir / "a64_trace_lifter_poc",
        ),
    ]

    info: dict[str, dict] = {}
    for name, cc, flags, src, dst in targets:
        srcs = [str(s) for s in src] if isinstance(src, list) else [str(src)]
        cmd = [cc, *flags, *srcs, "-o", str(dst)]
        res = run_cmd(cmd, check=False)
        if res.returncode != 0:
            raise RuntimeError(
                f"Failed to compile {name}: {' '.join(cmd)}\n{res.stderr}"
            )
        info[name] = {
            "compiler": cc,
            "compiler_version": compiler_version(cc),
            "flags": flags,
            "source": (
                [str(s.relative_to(REPO_ROOT)) for s in src]
                if isinstance(src, list)
                else str(src.relative_to(REPO_ROOT))
            ),
            "binary": str(dst),
            "binary_size_bytes": binary_size_bytes(dst),
            "sha256": sha256_file(dst),
        }
    return info


def parse_metrics(stdout: str) -> tuple[dict[str, float], dict[str, float]]:
    walls: dict[str, float] = {}
    meta: dict[str, float] = {}
    for line in stdout.splitlines():
        m = WALL_RE.match(line.strip())
        if m:
            walls[m.group(1)] = float(m.group(2))
        cb = CODE_BYTES_RE.search(line)
        if cb:
            meta["code_bytes"] = float(cb.group(1))
        cu = COMPILE_US_RE.search(line)
        if cu:
            meta["compile_us"] = float(cu.group(1))
    return walls, meta


def summarize_samples(values: list[float]) -> dict[str, float]:
    return {
        "n": float(len(values)),
        "median": statistics.median(values),
        "min": min(values),
        "max": max(values),
        "variance": statistics.variance(values) if len(values) > 1 else 0.0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--iters",
        type=int,
        default=5,
        help="Number of interleaved iterations per runner (default: 5)",
    )
    parser.add_argument(
        "--procs",
        type=int,
        default=1,
        help="Process count argument passed to arm64_dbt_bench (default: 1)",
    )
    parser.add_argument(
        "--qemu",
        type=Path,
        default=DEFAULT_QEMU,
        help="Path to QEMU Y qemu-aarch64 binary",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help="Output directory for compiled benchmark binaries",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write full JSON results",
    )
    args = parser.parse_args()

    if args.iters < 1:
        print("--iters must be >= 1", file=sys.stderr)
        return 1
    if not args.qemu.is_file():
        print(f"QEMU binary not found: {args.qemu}", file=sys.stderr)
        return 1

    print(f"Compiling targets into {args.out_dir} (no sanitizers, -O2)...")
    build_info = compile_targets(args.out_dir)
    qemu_info = {
        "binary": str(args.qemu),
        "binary_size_bytes": binary_size_bytes(args.qemu),
        "sha256": sha256_file(args.qemu),
    }

    runners = [
        ("native", [build_info["native_bench"]["binary"], str(args.procs)]),
        (
            "qemu_y",
            [str(args.qemu), build_info["aarch64_bench"]["binary"], str(args.procs)],
        ),
        ("tier2_poc", [build_info["tier2_poc"]["binary"]]),
        ("a64_lifter_poc", [build_info["a64_lifter_poc"]["binary"]]),
    ]

    samples: dict[str, dict[str, list[float]]] = {name: {} for name, _ in runners}
    extra_meta: dict[str, dict[str, list[float]]] = {name: {} for name, _ in runners}

    print(f"Running {args.iters} interleaved iteration(s)...")
    for it in range(args.iters):
        print(f"  Iteration {it + 1}/{args.iters}")
        for name, cmd in runners:
            res = run_cmd(cmd, check=False)
            if res.returncode != 0:
                print(
                    f"Runner {name} failed on iteration {it + 1} (rc={res.returncode}):\n"
                    f"{res.stderr}",
                    file=sys.stderr,
                )
                return 1
            walls, meta = parse_metrics(res.stdout)
            for k, v in walls.items():
                samples[name].setdefault(k, []).append(v)
            for k, v in meta.items():
                extra_meta[name].setdefault(k, []).append(v)

    summary: dict[str, dict] = {}
    for name, _ in runners:
        summary[name] = {
            "wall_s": {k: summarize_samples(v) for k, v in samples[name].items()},
            "meta": {k: summarize_samples(v) for k, v in extra_meta[name].items()},
        }

    report = {
        "git_head": git_head(),
        "iters": args.iters,
        "procs": args.procs,
        "cold_blocks_note": (
            "Sub-millisecond cold_blocks timings are dominated by timer noise and "
            "translation/startup jitter; do not treat a single ~8us sample as a "
            "headline speedup (e.g. do not claim 475x from one sample)."
        ),
        "build": build_info,
        "qemu_y": qemu_info,
        "summary": summary,
    }

    print("\n=== F1.3 Benchmark Summary ===")
    print(f"git_head: {report['git_head']}")
    print(f"iters: {args.iters}, procs: {args.procs}")
    print(f"qemu_y sha256: {qemu_info['sha256']} ({qemu_info['binary_size_bytes']} bytes)")
    for tname, tinfo in build_info.items():
        print(
            f"build {tname}: {tinfo['compiler']} {' '.join(tinfo['flags'])} "
            f"sha256={tinfo['sha256'][:16]}... size={tinfo['binary_size_bytes']}B"
        )
    print(f"\nNOTE: {report['cold_blocks_note']}")

    for name, _ in runners:
        print(f"\n[{name}]")
        for case, stats in summary[name]["wall_s"].items():
            print(
                f"  {case:<14s} median={stats['median']:.6f}s "
                f"min={stats['min']:.6f}s max={stats['max']:.6f}s "
                f"var={stats['variance']:.3e}"
            )
        for mk, stats in summary[name]["meta"].items():
            print(
                f"  {mk:<14s} median={stats['median']:.2f} "
                f"min={stats['min']:.2f} max={stats['max']:.2f}"
            )

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2) + "\n")
        print(f"\nWrote JSON report to {args.json_out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
