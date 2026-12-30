// SPDX-License-Identifier: GPL-3.0-or-later
#include "kernel/open_fd_snapshot.h"
#include "kernel/substrate_fd_ownership.h"
#include <cassert>
#include <cstring>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
#include <cstdio>
#include <cstdlib>

static std::vector<int> owned() {
  std::vector<int> all, result;
  assert(idroid::host_fds::snapshot_open_fds(all));
  for (int fd : all) if (idroid::substrate_fds::owns(fd)) result.push_back(fd);
  return result;
}

static void sweep() {
  std::vector<int> all;
  assert(idroid::host_fds::snapshot_open_fds(all));
  for (int fd : all) if (fd > 2 && !idroid::substrate_fds::owns(fd)) close(fd);
}

__attribute__((noinline)) static unsigned child_work(unsigned value) {
  volatile unsigned result = value;
  for (unsigned i = 0; i < 20000; ++i) result = result * 1664525u + 1013904223u;
  return result;
}

int main(int argc, char** argv) {
  assert(argc == 2);
  if (!strcmp(argv[1], "unsupported")) {
    errno = 0;
    assert(prctl(0x49444644, 1UL, 0UL, 0UL, 0UL) == -1 && errno == EINVAL);
    assert(owned().empty());
    puts("OWNED_FDS_UNSUPPORTED_OK");
    return 0;
  }
  assert(prctl(0x49444644, 1UL, 0UL, 0UL, 0UL) == 1);
  if (!strcmp(argv[1], "low-limit") || !strcmp(argv[1], "partial-limit")) {
    auto limited = owned();
    assert(limited.size() <= (!strcmp(argv[1], "low-limit") ? 0u : 1u));
    sweep();
    for (int fd : limited) assert(fcntl(fd, F_GETFD) >= 0);
    puts("OWNED_FDS_OK");
    return 0;
  }
  assert(prctl(0x49444644, 2UL, 0UL, 0UL, 0UL) == -1 && errno == EINVAL);
  assert(prctl(0x49444644, 1UL, 2UL, 0UL, 0UL) == -1 && errno == EINVAL);
  assert(prctl(0x49444644, 1UL, 1UL, 0UL, 1UL) == -1 && errno == EINVAL);
  auto before = owned();
  assert(before.size() >= 2);
  for (int fd : before) assert(fcntl(fd, F_GETFD) & FD_CLOEXEC);
  errno = EDOM;
  assert(idroid::substrate_fds::owns(before.front()) && errno == EDOM);
  int ordinary = open("/dev/null", O_RDONLY);
  int high = fcntl(ordinary, F_DUPFD_CLOEXEC, 2500);
  assert(high >= 2500 && !idroid::substrate_fds::owns(high));
  close(high);
  close(ordinary);
  if (!strcmp(argv[1], "fork") || !strcmp(argv[1], "inherit")) {
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
      auto child_owned = owned();
      assert(child_owned.size() >= before.size());
      sweep();
      for (int fd : child_owned) assert(idroid::substrate_fds::owns(fd));
      assert(child_work(1) != child_work(2));
      if (!strcmp(argv[1], "inherit")) _exit(0);
      char name[] = "/tmp/idroid-owned-lease-XXXXXX";
      int self = mkstemp(name);
      assert(self >= 0);
      unlink(name);
      char data[4096] = {};
      assert(write(self, data, sizeof data) == sizeof data);
      void* map = mmap(nullptr, 4096, PROT_READ | PROT_EXEC, MAP_PRIVATE, self, 0);
      assert(map != MAP_FAILED);
      close(self);
      auto with_lease = owned();
      assert(with_lease.size() > child_owned.size());
      sweep();
      for (int fd : with_lease) assert(fcntl(fd, F_GETFD) >= 0);
      munmap(map, 4096);
      _exit(0);
    }
    fprintf(stderr, "OWNED_CHILD_PID=%d\n", child);
    int status;
    assert(waitpid(child, &status, 0) == child && status == 0);
    for (int fd : before) assert(idroid::substrate_fds::owns(fd));
  } else if (!strcmp(argv[1], "reuse") || !strcmp(argv[1], "dup")) {
    int target = before.front();
    if (!strcmp(argv[1], "reuse")) {
      assert(close(target) == 0);
      assert(!idroid::substrate_fds::owns(target));
    }
    int source = open("/dev/null", O_RDONLY);
    assert(source >= 0 && dup2(source, target) == target);
    close(source);
    assert(!idroid::substrate_fds::owns(target));
    pid_t child = fork();
    assert(child >= 0);
    if (!child) _exit(fcntl(target, F_GETFD) < 0 ? 1 : 0);
    int status;
    assert(waitpid(child, &status, 0) == child && status == 0);
    assert(fcntl(target, F_GETFD) >= 0);
  } else if (!strcmp(argv[1], "cloexec")) {
    assert(syscall(SYS_close_range, 2000u, ~0u, 4u) == 0); // CLOEXEC, not close
    for (int fd : before) assert(idroid::substrate_fds::owns(fd));
  } else {
    assert(!strcmp(argv[1], "range") || !strcmp(argv[1], "split"));
    unsigned flags = !strcmp(argv[1], "split") ? 2 : 0; // CLOSE_RANGE_UNSHARE
    assert(syscall(SYS_close_range, 2000u, ~0u, flags) == 0);
    for (int fd : before) assert(!idroid::substrate_fds::owns(fd));
  }
  puts("OWNED_FDS_OK");
  return 0;
}
