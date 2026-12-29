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

    def test_renames_do_not_close_active_store_during_threads_or_fork(self) -> None:
        patch = (_REPO_ROOT / 'tools/linux_x86/patches/qemu-10.2-shared-tb-multi.patch').read_text()
        added = '\n'.join(line[1:] for line in patch.splitlines() if line.startswith('+') and not line.startswith('+++'))
        start = added.index('static void idroid_switch_multi_store(')
        end = added.index('\n}', start) + 2
        hook = added[start:end]
        harness = r"""
#include <assert.h>
#include <fcntl.h>
#include <pthread.h>
#include <sys/wait.h>
#include <unistd.h>
#include <stdlib.h>
HOOK
static int fd;
static void *reader(void *unused) {
    (void)unused;
    for (int i = 0; i < 50000; ++i) assert(fcntl(fd, F_GETFD) != -1);
    return NULL;
}
int main(void) {
    char path[] = "/tmp/idroid-store-test-XXXXXX";
    fd = mkstemp(path); assert(fd >= 0); unlink(path);
    pthread_t t; assert(pthread_create(&t, NULL, reader, NULL) == 0);
    for (int i = 0; i < 50000; ++i) {
        idroid_switch_multi_store(i & 1 ? "Preferences" : "MobileSafari");
    }
    pid_t child = fork(); assert(child >= 0);
    if (!child) { idroid_switch_multi_store("Files"); _exit(fcntl(fd, F_GETFD) == -1); }
    int status; assert(waitpid(child, &status, 0) == child);
    assert(WIFEXITED(status) && WEXITSTATUS(status) == 0);
    assert(pthread_join(t, NULL) == 0);
    assert(fcntl(fd, F_GETFD) != -1); close(fd);
    return 0;
}
""".replace('HOOK', hook)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'test.c'
            binary = Path(tmp) / 'test'
            source.write_text(harness)
            subprocess.run(['cc', '-std=c11', '-D_GNU_SOURCE', '-pthread', str(source), '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True, timeout=10)

    def test_runtime_name_switch_is_disabled(self) -> None:
        text = (_REPO_ROOT / 'tools/linux_x86/patches/qemu-10.2-shared-tb-multi.patch').read_text()
        self.assertIn('Runtime store switching is disabled', text)



if __name__ == "__main__":
    unittest.main()
