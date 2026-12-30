# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional capability is cached; live FD ownership and errors never are."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform.startswith('linux'), 'requires Linux prctl')
class SubstrateOwnershipTest(unittest.TestCase):
    def test_capability_absence_errors_reuse_and_fork(self):
        compiler = shutil.which('c++')
        if not compiler:
            self.skipTest('requires C++ compiler')
        source = r'''// SPDX-License-Identifier: GPL-3.0-or-later
#include "kernel/substrate_fd_ownership.h"
#include <cassert>
#include <cstdarg>
#include <cstring>
#include <sys/wait.h>
#include <unistd.h>
static const char* mode;
static int probes, checks;
static bool live = true;
extern "C" int __wrap_prctl(int option, ...) {
  assert(option == IDROID_FD_QUERY_PRCTL);
  va_list args;
  va_start(args, option);
  auto version = va_arg(args, unsigned long);
  auto operation = va_arg(args, unsigned long);
  auto fd = va_arg(args, unsigned long);
  auto reserved = va_arg(args, unsigned long);
  va_end(args);
  assert(version == 1 && reserved == 0);
  if (!operation) {
    ++probes;
    assert(!fd);
    if (!strcmp(mode, "absent")) { errno = EINVAL; return -1; }
    if (!strcmp(mode, "transient") && probes == 1) { errno = EINTR; return -1; }
    if (!strcmp(mode, "unexpected")) return 2;
    return 1;
  }
  ++checks;
  assert(operation == 1 && fd >= 2000);
  if (!strcmp(mode, "query-error")) { errno = EIO; return -1; }
  return fd == 2001 && live;
}
int main(int argc, char** argv) {
  assert(argc == 2);
  mode = argv[1];
  errno = EDOM;
  assert(!idroid::substrate_fds::owns(3) && probes == 0 && errno == EDOM);
  if (!strcmp(mode, "absent") || !strcmp(mode, "unexpected")) {
    assert(!idroid::substrate_fds::owns(2001));
    assert(!idroid::substrate_fds::owns(2001));
    assert(probes == 1 && checks == 0 && errno == EDOM);
  } else if (!strcmp(mode, "query-error")) {
    assert(!idroid::substrate_fds::owns(2001) && probes == 1 && checks == 1 && errno == EDOM);
  } else {
    if (!strcmp(mode, "transient")) assert(!idroid::substrate_fds::owns(2001));
    assert(idroid::substrate_fds::owns(2001) && errno == EDOM);
    live = false;
    assert(!idroid::substrate_fds::owns(2001) && errno == EDOM);
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
      assert(!idroid::substrate_fds::owns(2001));
      live = true;
      _exit(idroid::substrate_fds::owns(2001) ? 0 : 1);
    }
    int status;
    assert(waitpid(child, &status, 0) == child && status == 0);
    assert(!idroid::substrate_fds::owns(2001));
    assert(probes == (!strcmp(mode, "transient") ? 2 : 1));
  }
}
'''
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cpp, binary = root / 'test.cpp', root / 'test'
            cpp.write_text(source)
            subprocess.run([compiler, '-std=c++20', '-O2', '-Wall', '-Wextra', '-Werror',
                            '-I', str(Path(__file__).resolve().parents[2]), str(cpp),
                            '-Wl,--wrap=prctl', '-o', str(binary)], check=True, timeout=30)
            for mode in ('absent', 'unexpected', 'transient', 'query-error', 'live'):
                with self.subTest(mode=mode):
                    subprocess.run([str(binary), mode], check=True, timeout=5)


if __name__ == '__main__':
    unittest.main()
