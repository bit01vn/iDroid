// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <algorithm>
#include <cerrno>
#include <climits>
#include <dirent.h>
#include <vector>

namespace idroid::host_fds {

// Snapshot before closing anything: a partial directory read must never become
// a partial exec sweep. The caller supplies its existing fallback on failure.
inline bool snapshot_open_fds(std::vector<int>& result) {
  const int saved_errno = errno;
  DIR* directory = opendir("/proc/self/fd");
  if (!directory) return false;
  const int iterator_fd = dirfd(directory);
  if (iterator_fd < 0) {
    const int error = errno;
    closedir(directory);
    errno = error;
    return false;
  }
  std::vector<int> found;
  bool complete = false;
  for (;;) {
    errno = 0;
    dirent* entry = readdir(directory);
    if (!entry) {
      if (errno == EINTR) continue;
      complete = errno == 0;
      break;
    }
    int fd = 0;
    const char* name = entry->d_name;
    if (!*name) continue;
    while (*name >= '0' && *name <= '9') {
      const int digit = *name++ - '0';
      if (fd > (INT_MAX - digit) / 10) {
        fd = -1;
        break;
      }
      fd = fd * 10 + digit;
    }
    if (fd < 0 || *name || fd == iterator_fd) continue;
    found.push_back(fd);
  }
  const int read_errno = errno;
  closedir(directory);
  if (!complete) {
    errno = read_errno;
    return false;
  }
  std::sort(found.begin(), found.end());
  found.erase(std::unique(found.begin(), found.end()), found.end());
  result.swap(found);
  errno = saved_errno;
  return true;
}

}  // namespace idroid::host_fds
