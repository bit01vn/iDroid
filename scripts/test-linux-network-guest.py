#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in real Internet check: original firmware-free Mach-O, resolver bridge and TCP443.

Contacts example.com; does not test TLS, guest libc or a firmware app. Uses a
private synthetic root/scratch and never stops the user's running guest.
"""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

REPOSITORY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY))
sys.path.insert(0, str(REPOSITORY / "docker"))
from idroid_web_panel.linux_network_source import LinuxNetworkSource
from idroid_web_panel.network_snapshot_publisher import NetworkSnapshotPublisher
from tools.linux_x86.infrastructure.adapters.synthetic_macho_fixture_writer_adapter import (
    SyntheticMachoFixtureWriterAdapter,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qemu", type=Path,
                        default=REPOSITORY / "build/host-kernel-tools/qemu-user-build/qemu-aarch64")
    parser.add_argument("--ikernel", type=Path, default=REPOSITORY / "build/linux-arm64/ikernel")
    parser.add_argument("--helper", type=Path,
                        default=REPOSITORY / "build/native-exec-validation/exec-validation-helper")
    arguments = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="idroid-network-probe-") as temporary:
        directory = Path(temporary)
        source = REPOSITORY / "tests/host/linux_x86/guest_network_probe.S"
        subprocess.run(["aarch64-linux-gnu-as", str(source), "-o", str(directory / "probe.o")],
                       check=True, timeout=10)
        subprocess.run(["aarch64-linux-gnu-objcopy", "-O", "binary", "-j", ".text",
                        str(directory / "probe.o"), str(directory / "probe.bin")], check=True, timeout=10)
        writer = SyntheticMachoFixtureWriterAdapter()
        writer.write_smoke_root(directory / "root")
        image = bytearray(writer._build_smoke_dylinker())
        segment = writer._pack_segment_64(b"__TEXT", writer.DYLINKER_BASE, writer.GUEST_PAGE_SIZE, 7)
        image[32:32 + len(segment)] = segment
        code = (directory / "probe.bin").read_bytes()
        if writer.ENTRY_OFFSET + len(code) > len(image):
            raise RuntimeError("probe exceeds its synthetic image")
        image[writer.ENTRY_OFFSET:writer.ENTRY_OFFSET + len(code)] = code
        (directory / "root/usr/lib/dyld").write_bytes(image)
        publisher = NetworkSnapshotPublisher(directory)
        try:
            snapshot = LinuxNetworkSource().read()
            if snapshot.address is None:
                raise RuntimeError("the host has no effective IPv4 route")
            publisher.publish(snapshot, "routed")
            result = subprocess.run([str(arguments.qemu.resolve()), "-cpu", "max,pauth=off",
                str(arguments.ikernel.resolve()), "--syscall-user-dispatch", "--exec-validation-helper",
                str(arguments.helper.resolve()), "--root", str(directory / "root"),
                "--scratch", str(directory / "scratch"), "--panel-port", "0", "/bin/hello"],
                capture_output=True, text=True, timeout=30)
            print(result.stdout, end="")
            if (result.returncode or "IDROID_GUEST_RESOLVE4_OK" not in result.stdout
                    or "IDROID_GUEST_TCP443_OK" not in result.stdout):
                print(f"Guest network substrate probe failed (exit {result.returncode}).", file=sys.stderr)
                return 1
            print("PASS: guest resolver bridge and TCP443; TLS/libc/app delivery remain separate checks.")
            return 0
        finally:
            publisher.close()


if __name__ == "__main__":
    raise SystemExit(main())
