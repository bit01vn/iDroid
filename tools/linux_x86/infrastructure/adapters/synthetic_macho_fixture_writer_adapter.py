# SPDX-License-Identifier: GPL-3.0-or-later
"""Clean-room generator for a minimal arm64 Mach-O rootfs to smoke-test ikernel traps."""

from __future__ import annotations

import os
import struct
from pathlib import Path


class SyntheticMachoFixtureWriterAdapter:
    """Writes a firmware-free synthetic arm64 Mach-O rootfs exercising Darwin svc #0x80 traps."""

    GUEST_PAGE_SIZE = 0x4000
    MH_MAGIC_64 = 0xFEEDFACF
    CPU_TYPE_ARM64 = 0x0100000C
    MH_EXECUTE = 2
    MH_DYLINKER = 7
    LC_SEGMENT_64 = 0x19
    LC_UNIXTHREAD = 0x5
    ARM_THREAD_STATE64 = 6
    ARM_THREAD_STATE64_COUNT = 68

    CACHE_BASE = 0x180000000
    EXECUTABLE_BASE = 0x100000000
    DYLINKER_BASE = 0x104000000
    ENTRY_OFFSET = 0x400
    MESSAGE_OFFSET = 0x500
    SMOKE_BANNER = b"IDROID_HOST_KERNEL_MACHO_OK pid=100\n"

    def write_smoke_root(self, root_directory: Path) -> Path:
        cache_dir = root_directory / "System" / "Library" / "Caches" / "com.apple.dyld"
        bin_dir = root_directory / "bin"
        dyld_dir = root_directory / "usr" / "lib"
        for directory in (cache_dir, bin_dir, dyld_dir):
            directory.mkdir(parents=True, exist_ok=True)

        cache_path = cache_dir / "dyld_shared_cache_arm64e"
        cache_path.write_bytes(self._build_minimal_shared_cache())

        hello_path = bin_dir / "hello"
        hello_path.write_bytes(self._build_minimal_executable())
        os.chmod(hello_path, 0o755)

        dyld_path = dyld_dir / "dyld"
        dyld_path.write_bytes(self._build_smoke_dylinker())
        os.chmod(dyld_path, 0o755)

        return root_directory

    def _build_minimal_shared_cache(self) -> bytes:
        image = bytearray(self.GUEST_PAGE_SIZE)
        magic = b"dyld_v1  arm64e\x00"
        image[0 : len(magic)] = magic
        # mappingOffset = 0x200, mappingCount = 1
        struct.pack_into("<II", image, 0x10, 0x200, 1)
        # sharedRegionSize at 0xE8
        struct.pack_into("<Q", image, 0xE8, self.GUEST_PAGE_SIZE)
        # CacheMapping: addr, size, file_off, max_prot, init_prot (PROT_READ = 1)
        struct.pack_into("<QQQII", image, 0x200, self.CACHE_BASE, self.GUEST_PAGE_SIZE, 0, 1, 1)
        return bytes(image)

    def _build_minimal_executable(self) -> bytes:
        image = bytearray(self.GUEST_PAGE_SIZE)
        seg_cmd = self._pack_segment_64(b"__TEXT", self.EXECUTABLE_BASE, self.GUEST_PAGE_SIZE, 5)
        struct.pack_into(
            "<IIIIIIII",
            image,
            0,
            self.MH_MAGIC_64,
            self.CPU_TYPE_ARM64,
            0,
            self.MH_EXECUTE,
            1,
            len(seg_cmd),
            0,
            0,
        )
        image[32 : 32 + len(seg_cmd)] = seg_cmd
        return bytes(image)

    def _build_smoke_dylinker(self) -> bytes:
        image = bytearray(self.GUEST_PAGE_SIZE)
        seg_cmd = self._pack_segment_64(b"__TEXT", self.DYLINKER_BASE, self.GUEST_PAGE_SIZE, 5)
        thread_cmd = self._pack_unixthread_arm64(self.DYLINKER_BASE + self.ENTRY_OFFSET)
        cmds = seg_cmd + thread_cmd
        struct.pack_into(
            "<IIIIIIII",
            image,
            0,
            self.MH_MAGIC_64,
            self.CPU_TYPE_ARM64,
            0,
            self.MH_DYLINKER,
            2,
            len(cmds),
            0,
            0,
        )
        image[32 : 32 + len(cmds)] = cmds

        instructions = self._encode_smoke_aarch64_program()
        for index, word in enumerate(instructions):
            struct.pack_into("<I", image, self.ENTRY_OFFSET + index * 4, word)

        image[self.MESSAGE_OFFSET : self.MESSAGE_OFFSET + len(self.SMOKE_BANNER)] = (
            self.SMOKE_BANNER
        )
        return bytes(image)

    def _pack_segment_64(self, name: bytes, vmaddr: int, size: int, prot: int) -> bytes:
        padded_name = name.ljust(16, b"\x00")[:16]
        return struct.pack(
            "<II16sQQQQIIII",
            self.LC_SEGMENT_64,
            72,
            padded_name,
            vmaddr,
            size,
            0,
            size,
            prot,
            prot,
            0,
            0,
        )

    def _pack_unixthread_arm64(self, entry_pc: int) -> bytes:
        cmd_size = 16 + 34 * 8
        buf = bytearray(cmd_size)
        struct.pack_into(
            "<IIII",
            buf,
            0,
            self.LC_UNIXTHREAD,
            cmd_size,
            self.ARM_THREAD_STATE64,
            self.ARM_THREAD_STATE64_COUNT,
        )
        # ARM_THREAD_STATE64: x0..x28 (29), fp (29), lr (30), sp (31), pc (32), cpsr (33)
        struct.pack_into("<Q", buf, 16 + 32 * 8, entry_pc)
        return bytes(buf)

    def _encode_smoke_aarch64_program(self) -> tuple[int, ...]:
        # Instruction sequence at ENTRY_OFFSET (0x400), message at MESSAGE_OFFSET (0x500):
        #  0: movn w16, #2       (w16 = -3 = MACH_ARM_TRAP_ABSTIME)
        #  1: svc  #0x80         (Mach absolute_time -> x0)
        #  2: cbz  x0, fail_time (+11 instructions -> index 13)
        #  3: movz x16, #20      (Darwin BSD SYS_getpid)
        #  4: svc  #0x80         (getpid -> x0 = 100)
        #  5: sub  x1, x0, #100
        #  6: cbnz x1, fail_pid  (+9 instructions -> index 15)
        #  7: movz x0, #1        (fd = stdout)
        #  8: adr  x1, +0xE0     (0x420 + 0xE0 = 0x500 -> SMOKE_BANNER)
        #  9: movz x2, #len      (byte count)
        # 10: movz x16, #4       (Darwin BSD SYS_write)
        # 11: svc  #0x80
        # 12: movz x0, #0        (exit code 0)
        # 13: movz x16, #1       (Darwin BSD SYS_exit)
        # 14: svc  #0x80
        # 15: movz x0, #10       (fail_time -> exit 10)
        # 16: movz x16, #1
        # 17: svc  #0x80
        # 18: movz x0, #11       (fail_pid -> exit 11)
        # 19: movz x16, #1
        # 20: svc  #0x80
        svc_darwin = 0xD4001001
        adr_delta = (self.MESSAGE_OFFSET - (self.ENTRY_OFFSET + 8 * 4))
        adr_immlo = adr_delta & 0x3
        adr_immhi = (adr_delta >> 2) & 0x7FFFF
        adr_x1 = 0x10000001 | (adr_immlo << 29) | (adr_immhi << 5)
        msg_len = len(self.SMOKE_BANNER)
        return (
            0x12800050,                     # movn w16, #2 (-3)
            svc_darwin,                     # svc #0x80
            0xB4000000 | (13 << 5) | 0,     # cbz x0, +13*4 (index 15)
            0xD2800290,                     # movz x16, #20 (SYS_getpid)
            svc_darwin,                     # svc #0x80
            0xD1019001,                     # sub x1, x0, #100
            0xB5000000 | (12 << 5) | 1,     # cbnz x1, +12*4 (index 18)
            0xD2800020,                     # movz x0, #1 (stdout)
            adr_x1,                         # adr x1, SMOKE_BANNER
            0xD2800002 | (msg_len << 5),    # movz x2, #len(SMOKE_BANNER)
            0xD2800090,                     # movz x16, #4 (SYS_write)
            svc_darwin,                     # svc #0x80
            0xD2800000,                     # movz x0, #0
            0xD2800030,                     # movz x16, #1 (SYS_exit)
            svc_darwin,                     # svc #0x80
            0xD2800140,                     # movz x0, #10
            0xD2800030,                     # movz x16, #1 (SYS_exit)
            svc_darwin,                     # svc #0x80
            0xD2800160,                     # movz x0, #11
            0xD2800030,                     # movz x16, #1 (SYS_exit)
            svc_darwin,                     # svc #0x80
        )
