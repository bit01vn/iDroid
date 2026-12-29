# SPDX-License-Identifier: GPL-3.0-or-later
"""Integration tests for multi-file TB cache store, routing, and >100 MiB capacity."""

import ctypes
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.linux_x86.domain.tb_cache_policy import TbCachePolicy

_REPO_ROOT = Path(__file__).resolve().parents[4]
_STORE_C = _REPO_ROOT / "tools" / "linux_x86" / "shared_tb" / "store.c"
_STORE_H = _REPO_ROOT / "tools" / "linux_x86" / "shared_tb" / "store.h"


class TestMultiFileTbCache(unittest.TestCase):
    def test_large_packed_store_lifts_1656b_ceiling_and_interns_records(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            so_path = tmp_path / "libstore.so"
            subprocess.run(
                [
                    "gcc",
                    "-shared",
                    "-fPIC",
                    "-O2",
                    "-pthread",
                    "-I",
                    str(_STORE_H.parent),
                    str(_STORE_C),
                    "-o",
                    str(so_path),
                ],
                check=True,
            )
            lib = ctypes.CDLL(str(so_path))
            # SharedTbStore is ~8 MiB; allocate via ctypes byte buffer
            store_buf = (ctypes.c_ubyte * (9 * 1024 * 1024))()
            core_path = str(tmp_path / "shared_core.tb").encode("utf-8")
            rc = lib.shared_tb_open_packed_sized(store_buf, core_path, ctypes.c_size_t(4096))
            self.assertEqual(rc, 0)

            # Verify >1656B payload (e.g. 3000B) succeeds in 4096B packed mode
            key = b"IDPRE002" + b"\x11" * 32 + b"\x00" * 288
            payload = b"\x90" * 3000
            offset = ctypes.c_longlong(0)
            reused = ctypes.c_int(0)
            rc = lib.shared_tb_intern(
                store_buf,
                key,
                ctypes.c_size_t(len(key)),
                payload,
                ctypes.c_size_t(len(payload)),
                ctypes.byref(offset),
                ctypes.byref(reused),
            )
            self.assertEqual(rc, 0)
            self.assertEqual(reused.value, 0)

            # Verify find retrieves exact 3000B payload
            out_buf = (ctypes.c_ubyte * 4096)()
            out_len = ctypes.c_size_t(0)
            out_off = ctypes.c_longlong(0)
            rc = lib.shared_tb_find(
                store_buf,
                key,
                ctypes.c_size_t(len(key)),
                out_buf,
                ctypes.c_size_t(4096),
                ctypes.byref(out_len),
                ctypes.byref(out_off),
            )
            self.assertEqual(rc, 0)
            self.assertEqual(out_len.value, 3000)
            self.assertEqual(bytes(out_buf[:3000]), payload)

            lib.shared_tb_close(store_buf)

    def test_multi_file_policy_separates_core_and_apps(self) -> None:
        policy = TbCachePolicy()
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            core = policy.cache_path(cache_dir, "/System/Library/Frameworks/UIKit.framework/UIKit")
            prefs = policy.cache_path(cache_dir, "/Applications/Preferences.app/Preferences")
            safari = policy.cache_path(cache_dir, "/Applications/MobileSafari.app/MobileSafari")
            self.assertEqual(core.name, "shared_core.tb")
            self.assertEqual(prefs.name, "app_Preferences.tb")
            self.assertEqual(safari.name, "app_MobileSafari.tb")

    def test_multi_tb_patch_guards_pc_normalization_with_cf_pcrel(self) -> None:
        patch_path = (
            Path(__file__).resolve().parents[4]
            / "tools/linux_x86/patches/qemu-10.2-shared-tb-multi.patch"
        )
        text = patch_path.read_text(encoding="utf-8")
        # Non-CF_PCREL TBs bake absolute guest PCs into generated host code;
        # stripping ASLR slide from key->pc without CF_PCREL causes SIGSEGV on replay.
        self.assertIn("state.cflags & CF_PCREL", text)

    def test_multi_tb_patch_routes_prctl_exec_to_app_store(self) -> None:
        patch_path = (
            Path(__file__).resolve().parents[4]
            / "tools/linux_x86/patches/qemu-10.2-shared-tb-multi.patch"
        )
        text = patch_path.read_text(encoding="utf-8")
        self.assertIn("idroid_switch_multi_store", text)
        self.assertIn("idroid_app_store", text)


if __name__ == "__main__":
    unittest.main()
