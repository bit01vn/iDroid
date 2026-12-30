# SPDX-License-Identifier: GPL-3.0-or-later

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]

C_PROBE = r"""
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/memfd.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef F_ADD_SEALS
#define F_ADD_SEALS 1033
#endif
#ifndef F_GET_SEALS
#define F_GET_SEALS 1034
#endif
#ifndef F_SEAL_SEAL
#define F_SEAL_SEAL 0x0001
#endif
#ifndef F_SEAL_SHRINK
#define F_SEAL_SHRINK 0x0002
#endif
#ifndef F_SEAL_GROW
#define F_SEAL_GROW 0x0004
#endif
#ifndef F_SEAL_WRITE
#define F_SEAL_WRITE 0x0008
#endif

int main(void) {
  const size_t page_sz = (size_t)sysconf(_SC_PAGESIZE);
  const int expected_seals = F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE | F_SEAL_SEAL;

  int fd = (int)syscall(SYS_memfd_create, "test-tsd", MFD_CLOEXEC | MFD_ALLOW_SEALING);
  if (fd < 0) {
    perror("memfd_create");
    return 1;
  }

  uint32_t orig = 0x11223344u;
  if (write(fd, &orig, sizeof(orig)) != sizeof(orig) || ftruncate(fd, (off_t)page_sz) != 0) {
    perror("write/ftruncate");
    return 1;
  }

  if (fcntl(fd, F_ADD_SEALS, expected_seals) != 0) {
    perror("F_ADD_SEALS");
    return 1;
  }

  int seals = fcntl(fd, F_GET_SEALS);
  if (seals != expected_seals) {
    fprintf(stderr, "unexpected seals: 0x%x != 0x%x\n", seals, expected_seals);
    return 1;
  }

  void* map = mmap(NULL, page_sz, PROT_READ | PROT_EXEC, MAP_PRIVATE, fd, 0);
  if (map == MAP_FAILED) {
    perror("mmap");
    return 1;
  }

  if (mprotect(map, page_sz, PROT_READ | PROT_WRITE) != 0) {
    perror("mprotect RW");
    return 1;
  }
  uint32_t edited = 0x55667788u;
  memcpy(map, &edited, sizeof(edited));
  if (mprotect(map, page_sz, PROT_READ | PROT_EXEC) != 0) {
    perror("mprotect RX");
    return 1;
  }

  uint32_t mapped_val = 0;
  memcpy(&mapped_val, map, sizeof(mapped_val));
  if (mapped_val != edited) {
    fprintf(stderr, "MAP_PRIVATE COW edit failed: 0x%x\n", mapped_val);
    return 1;
  }

  uint32_t fd_val = 0;
  if (pread(fd, &fd_val, sizeof(fd_val), 0) != sizeof(fd_val) || fd_val != orig) {
    fprintf(stderr, "sealed memfd was modified: 0x%x\n", fd_val);
    return 1;
  }

  pid_t pid = fork();
  if (pid < 0) {
    perror("fork");
    return 1;
  }
  if (pid == 0) {
    if (mprotect(map, page_sz, PROT_READ | PROT_WRITE) != 0) _exit(2);
    uint32_t child_val = 0x99aabbccu;
    memcpy(map, &child_val, sizeof(child_val));
    _exit(0);
  }
  int status = 0;
  if (waitpid(pid, &status, 0) != pid || !WIFEXITED(status) || WEXITSTATUS(status) != 0) {
    fprintf(stderr, "child COW failed\n");
    return 1;
  }
  memcpy(&mapped_val, map, sizeof(mapped_val));
  if (mapped_val != edited) {
    fprintf(stderr, "parent mapping changed after child COW: 0x%x\n", mapped_val);
    return 1;
  }

  int mut_fd = (int)syscall(SYS_memfd_create, "test-mutable", MFD_CLOEXEC);
  if (mut_fd < 0) {
    perror("memfd_create mutable");
    return 1;
  }
  int mut_seals = fcntl(mut_fd, F_GET_SEALS);
  if (mut_seals < 0 || (mut_seals & F_SEAL_WRITE) != 0) {
    fprintf(stderr, "mutable memfd unexpectedly write-sealed: 0x%x\n", mut_seals);
    return 1;
  }

  close(mut_fd);
  munmap(map, page_sz);
  close(fd);
  return 0;
}
"""


class TsdMemfdSealingTest(unittest.TestCase):
    def test_loader_seals_only_completed_tsd_copy_and_preserves_map_private(self) -> None:
        loader_src = (REPO_ROOT / "kernel" / "loader.cpp").read_text()
        m = re.search(r"bool map_tsd_run\(.*?\n\}\n", loader_src, re.DOTALL)
        self.assertIsNotNone(m, "map_tsd_run not found in kernel/loader.cpp")
        body = m.group(0)
        self.assertIn("MFD_CLOEXEC | MFD_ALLOW_SEALING", body)
        self.assertIn("errno == EINVAL", body)
        self.assertIn("F_ADD_SEALS", body)
        self.assertIn("F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE | F_SEAL_SEAL", body)
        self.assertIn("MAP_PRIVATE", body)

        for rel in ("kernel/shm.cpp", "kernel/commpage.cpp", "kernel/vm.cpp"):
            src = (REPO_ROOT / rel).read_text()
            self.assertNotIn("F_ADD_SEALS", src, f"{rel} must not seal mutable memfds")
            self.assertNotIn("MFD_ALLOW_SEALING", src, f"{rel} must not enable sealing")

    def test_sealed_memfd_allows_map_private_cow_and_leaves_mutable_unsealed(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            src_path = os.path.join(tmpdir, "probe.c")
            bin_path = os.path.join(tmpdir, "probe")
            with open(src_path, "w") as f:
                f.write(C_PROBE)
            subprocess.run(["cc", "-O2", "-Wall", "-Werror", src_path, "-o", bin_path], check=True)
            subprocess.run([bin_path], check=True)


if __name__ == "__main__":
    unittest.main()
