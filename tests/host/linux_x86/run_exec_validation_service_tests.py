# SPDX-License-Identifier: GPL-3.0-or-later
"""Run real native and translated service fixtures, including daemon ownership."""

import os
from pathlib import Path
import re
import subprocess
import sys
import time


def run(command, expected=0):
    result = subprocess.run(command, capture_output=True, text=True, timeout=40)
    print(result.stdout, end="")
    if result.returncode != expected:
        print(result.stderr, end="", file=sys.stderr)
        raise AssertionError(f"{command}: exit {result.returncode}, expected {expected}")
    return result


def wait_for_service_exit(output):
    match = re.search(r"SERVICE_PID=(\d+)", output)
    if not match:
        raise AssertionError("fixture did not report helper PID")
    service = Path("/proc") / match[1]
    deadline = time.monotonic() + 5
    while service.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    if service.exists():
        raise AssertionError(f"helper {match[1]} not reaped after final client closed")


def main():
    if len(sys.argv) != 7:
        raise SystemExit("usage: runner QEMU NATIVE_FIXTURE ARM64_FIXTURE POLICY_FIXTURE HELPER BAD_HELPER")
    translator, native, translated, policy, helper, bad_helper = map(os.path.abspath, sys.argv[1:])
    for fixture in ([native], [translator, translated]):
        run([*fixture, helper])
        run([*fixture, "/definitely/missing/idroid-helper", "--bad-start"])
        for name in ("bad-ready", "timeout-ready", "short-reply", "bad-reply", "closed-reply"):
            executable = str(Path(bad_helper).with_name(name))
            os.symlink(bad_helper, executable) if not os.path.lexists(executable) else None
            started = time.monotonic()
            run([*fixture, executable, "--bad-start" if "ready" in name else "--bad-reply"])
            if "ready" in name and time.monotonic() - started > 6.5:
                raise AssertionError("invalid helper startup exceeded bounded readiness deadline")
        for mode in ("--lifetime", "--orphan"):
            result = run([*fixture, helper, mode])
            if mode == "--orphan" and "PASS: inherited client survives creator exit" not in result.stdout:
                raise AssertionError("inherited client could not validate after creator exited")
            wait_for_service_exit(result.stdout)
    # This is the unchanged native algorithm on a translator that cannot meet
    # CLONE_VM|CLONE_VFORK. Require the diagnosed errno, not an unrelated crash.
    baseline = run([translator, policy, helper, "--native-control"], expected=1)
    if "got 22" not in baseline.stderr or "native=1" not in baseline.stdout:
        raise AssertionError("native-path RED control did not reproduce the known clone failure")
    run([translator, policy, helper])
    print("PASS: service native/translated regressions; actual proc validator RED/GREEN")


if __name__ == "__main__":
    main()
