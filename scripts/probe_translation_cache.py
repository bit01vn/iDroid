#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure QEMU user-mode cache memory with an original synthetic Linux ARM64 ELF.

No firmware, ikernel, guest root, or existing process is executed or changed.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import tempfile
import time


class TranslationCacheProbe:
    """Compare resident memory and retranslation cost of a bounded code working set."""

    def __init__(self, translator: Path, blocks: int, passes: int, timeout: float):
        self.translator = translator
        self.blocks = blocks
        self.passes = passes
        self.timeout = timeout

    def executable_image(self) -> bytes:
        # x3 counts passes. Every add/branch pair creates one translation block.
        instructions = [0xd2800003 | (self.passes << 5)]
        body = struct.pack("<II", 0x91000400, 0x14000001) * self.blocks
        # write(1, "READY\n", 6), decrement pass count, repeat body, then idle.
        branch_offset = -(self.blocks * 8 + 24) // 4
        ending = [0xd2800020, 0x100000e1, 0xd28000c2, 0xd2800808,
                  0xd4000001, 0xf1000463, 0x54000001 | ((branch_offset & 0x7ffff) << 5),
                  0x14000000]
        code = struct.pack("<I", instructions[0]) + body
        code += b"".join(struct.pack("<I", value) for value in ending) + b"READY\n"
        header = b"\x7fELF" + bytes([2, 1, 1]) + bytes(9)
        header += struct.pack("<HHIQQQIHHHHHH", 2, 183, 1, 0x400078, 64, 0, 0,
                              64, 56, 1, 0, 0, 0)
        segment = struct.pack("<IIQQQQQQ", 1, 5, 0, 0x400000, 0x400000,
                              120 + len(code), 120 + len(code), 0x1000)
        return header + segment + code

    @staticmethod
    def memory(process_identifier: int) -> dict:
        directory = Path(f"/proc/{process_identifier}")
        rollup = (directory / "smaps_rollup").read_text()
        values = {}
        for key in ("Rss", "Pss", "Private_Dirty", "Swap"):
            values[key] = int(re.search(r"^" + key + r":\s+(\d+)", rollup, re.M)[1])
        executable_anonymous = 0
        for section in re.split(r"(?=^[0-9a-f]+-[0-9a-f]+ )",
                                (directory / "smaps").read_text(), flags=re.M):
            lines = section.splitlines()
            if not lines:
                continue
            fields = lines[0].split()
            if len(fields) == 5 and "x" in fields[1]:
                match = re.search(r"^Pss:\s+(\d+)", section, re.M)
                if match:
                    executable_anonymous += int(match[1])
        values["anonymous_executable_pss"] = executable_anonymous
        return values

    def measure(self, cache_mib: int, executable: Path) -> dict:
        environment = dict(os.environ)
        environment.pop("QEMU_TB_SIZE", None)
        if cache_mib:
            environment["QEMU_TB_SIZE"] = str(cache_mib)
        started = time.monotonic()
        process = subprocess.Popen([str(self.translator), str(executable)],
                                   env=environment, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, bufsize=0)
        durations = []
        try:
            for _ in range(self.passes):
                if not select.select([process.stdout], [], [], self.timeout)[0]:
                    raise RuntimeError("synthetic workload timed out")
                ready = process.stdout.readline()
                if ready != b"READY\n":
                    raise RuntimeError(f"synthetic workload failed: {ready!r}; exit={process.poll()}")
                now = time.monotonic()
                durations.append(round(now - started, 6))
                started = now
            return {"cache_mib": cache_mib or "translator-default", "blocks": self.blocks,
                    "passes_seconds": durations, "memory_kib": self.memory(process.pid)}
        finally:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            process.stdout.close()
            process.stderr.close()

    def run(self, cache_sizes: list[int]):
        with tempfile.TemporaryDirectory(prefix="idroid-translation-cache-") as directory:
            executable = Path(directory) / "synthetic-aarch64"
            executable.write_bytes(self.executable_image())
            executable.chmod(0o755)
            for cache_mib in cache_sizes:
                print(json.dumps(self.measure(cache_mib, executable)), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--translator", type=Path, default=Path(__file__).resolve().parents[1] /
                        "build/host-kernel-tools/qemu-user-build/qemu-aarch64")
    parser.add_argument("--blocks", type=int, default=131000)
    parser.add_argument("--passes", type=int, default=3)
    parser.add_argument("--cache-mib", type=int, nargs="+", default=[0, 8, 32, 64],
                        help="cache sizes; 0 means translator default")
    parser.add_argument("--timeout", type=float, default=15)
    arguments = parser.parse_args()
    if not 1 <= arguments.blocks <= 131000 or not 1 <= arguments.passes <= 65535:
        parser.error("blocks must be 1..131000 and passes 1..65535")
    if any(size < 0 or size > 4294967295 for size in arguments.cache_mib) or arguments.timeout <= 0:
        parser.error("cache sizes must fit uint32 and timeout must be positive")
    TranslationCacheProbe(arguments.translator.resolve(), arguments.blocks,
                          arguments.passes, arguments.timeout).run(arguments.cache_mib)


if __name__ == "__main__":
    main()
