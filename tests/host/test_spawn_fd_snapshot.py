# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the production spawn sweep with real descriptors and /proc read faults."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.host.test_exec_cloexec import function


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(sys.platform.startswith('linux'), 'requires Linux /proc/self/fd')
class SpawnFdSnapshotTest(unittest.TestCase):
    def test_open_slots_keep_actions_internal_fds_and_read_failure_fallback(self):
        compiler = shutil.which('c++')
        if not compiler:
            self.skipTest('requires a C++ compiler')
        sweep = function((ROOT / 'kernel/proc.cpp').read_text(), 'if (flags & 0x4000)')
        source = r'''// SPDX-License-Identifier: GPL-3.0-or-later
#include "kernel/open_fd_snapshot.h"
#include <cassert>
#include <cstdlib>
#include <cstdio>
#include <fcntl.h>
#include <string>
#include <unistd.h>
#include <sys/wait.h>
static std::string mode;
static int read_calls, attempts, events, internal_low, internal_high;
extern "C" DIR* __real_opendir(const char*);
extern "C" dirent* __real_readdir(DIR*);
extern "C" DIR* __wrap_opendir(const char* name) {
  if (mode == "open-error") { mode = "fallback"; errno = EMFILE; return nullptr; }
  return __real_opendir(name);
}
extern "C" dirent* __wrap_readdir(DIR* directory) {
  ++read_calls;
  if (mode == "eintr") { mode = "normal"; errno = EINTR; return nullptr; }
  if (mode == "read-error" && read_calls == 4) {
    mode = "fallback"; errno = EIO; return nullptr;
  }
  return __real_readdir(directory);
}
namespace idroid {
namespace kevent { void fd_gone(int) { ++events; } }
namespace fsevents { void forget(int) {} }
namespace trap {
bool is_internal_exec_fd(int fd) { return fd == internal_low || fd == internal_high; }
void net_fd_closed(int) {}
void close_guest_slot(int fd) { ++attempts; ::close(fd); }
}
static int run(bool setexec, const char* fault) {
  const int source = open("/dev/null", O_RDONLY);
  assert(source >= 3);
  const int kept = dup(source), removed = dup(source);
  internal_low = dup(source);
  const int kept_high = fcntl(source, F_DUPFD_CLOEXEC, 1400);
  const int removed_high = fcntl(source, F_DUPFD_CLOEXEC, 1600);
  internal_high = fcntl(source, F_DUPFD_CLOEXEC, 1800);
  assert(kept >= 0 && removed >= 0 && internal_low >= 0 && kept_high >= 1400 &&
         removed_high >= 1600 && internal_high >= 1800);
  bool keep[1025] = {};
  keep[0] = keep[1] = keep[2] = keep[kept] = true;
  std::vector<int> keep_high{kept_high};
  unsigned flags = 0x4000;
  mode = fault;
  // PRODUCTION_SWEEP
  assert(fcntl(source, F_GETFD) == -1 && errno == EBADF);
  assert(fcntl(removed, F_GETFD) == -1 && errno == EBADF);
  assert(fcntl(removed_high, F_GETFD) == -1 && errno == EBADF);
  for (int fd : {0, 1, 2, kept, kept_high, internal_low, internal_high})
    assert(fcntl(fd, F_GETFD) >= 0);
  assert(events == (setexec ? attempts : 0));
  if (mode == "fallback") assert(attempts > 1000);
  else assert(attempts == 3);
  // Reuse the just-closed low slot, then fork: no stale iterator may close it.
  int reused = open("/dev/null", O_RDONLY);
  assert(reused == source);
  pid_t child = fork();
  assert(child >= 0);
  if (!child) _exit(fcntl(reused, F_GETFD) < 0 ? 1 : 0);
  int status;
  assert(waitpid(child, &status, 0) == child && status == 0);
  printf("SPAWN_FDS_OK attempts=%d\n", attempts);
  return 0;
}
}
int main(int argc, char** argv) {
  assert(argc == 3);
  return idroid::run(atoi(argv[1]) != 0, argv[2]);
}
'''.replace('// PRODUCTION_SWEEP', sweep)
        with tempfile.TemporaryDirectory(prefix='idroid-spawn-snapshot-') as temp:
            root = Path(temp)
            cpp = root / 'test.cpp'
            binary = root / 'test'
            cpp.write_text(source)
            subprocess.run([compiler, '-std=c++20', '-O2', '-Wall', '-Wextra', '-Werror',
                            '-I', str(ROOT), str(cpp), '-Wl,--wrap=opendir,--wrap=readdir',
                            '-o', str(binary)], check=True, timeout=30)
            qemu = os.environ.get('IDROID_ASYNC_QEMU')
            commands = [[str(binary)]]
            if qemu:
                arm = root / 'test-arm64'
                subprocess.run(['aarch64-linux-gnu-g++', '-std=c++20', '-O2', '-static',
                                '-pthread', '-I', str(ROOT), str(cpp),
                                '-Wl,--wrap=opendir,--wrap=readdir', '-o', str(arm)],
                               check=True, timeout=30)
                commands.append([qemu, str(arm)])
            for command in commands:
                for setexec in ('0', '1'):
                    for fault in ('normal', 'eintr', 'open-error', 'read-error'):
                        with self.subTest(command=command[0], setexec=setexec, fault=fault):
                            result = subprocess.run([*command, setexec, fault],
                                                    capture_output=True, text=True, timeout=15,
                                                    env={key: value for key, value in os.environ.items()
                                                         if not key.startswith('IDROID_QEMU_')})
                            self.assertEqual(result.returncode, 0, result.stderr[-2000:])
                            self.assertIn('SPAWN_FDS_OK', result.stdout)


if __name__ == '__main__':
    unittest.main()
