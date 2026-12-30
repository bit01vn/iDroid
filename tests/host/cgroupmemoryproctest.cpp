// SPDX-License-Identifier: GPL-3.0-or-later

// Integration test for proc.cpp's host memory sampling. fopen is redirected to
// in-memory fixtures so the test never reads or changes host memory controls.
#include <cstdio>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

#include "../../kernel/proc.cpp"

namespace {
using Entry = std::pair<const char*, const char*>;
std::vector<Entry> files;
int failures;
constexpr const char* kMeminfo =
    "MemTotal: 33554432 kB\nMemAvailable: 15728640 kB\n";

void fixture(std::initializer_list<Entry> additions) {
  files.clear();
  files.emplace_back("/proc/meminfo", kMeminfo);
  files.emplace_back("/proc/self/cgroup", "0::/team/job\n");
  for (auto entry : additions) files.push_back(entry);
}

void check(const char* label, uint64_t expected) {
  uint64_t actual = 0;
  bool ok = idroid::proc::host_mem_available_bytes(&actual) && actual == expected;
  std::printf("  %-50s %s (got %llu, expected %llu)\n", label, ok ? "ok" : "FAIL",
              static_cast<unsigned long long>(actual), static_cast<unsigned long long>(expected));
  if (!ok) ++failures;
}
}  // namespace

extern "C" FILE* __real_fopen(const char*, const char*);
extern "C" FILE* __wrap_fopen(const char* path, const char* mode) {
  for (const auto& entry : files) {
    if (std::strcmp(path, entry.first) == 0) {
      return fmemopen(const_cast<char*>(entry.second), std::strlen(entry.second), mode);
    }
  }
  if (std::strncmp(path, "/sys/fs/cgroup/", 15) == 0) {
    for (const auto& entry : files) {
      if (std::strcmp(path, entry.first) == 0) {
        return fmemopen(const_cast<char*>(entry.second), std::strlen(entry.second), mode);
      }
    }
    return nullptr;
  }
  return __real_fopen(path, mode);
}

int main() {
  fixture({{"/sys/fs/cgroup/team/job/memory.max", "17179869184\n"},
           {"/sys/fs/cgroup/team/job/memory.current", "16106127360\n"},
           {"/sys/fs/cgroup/team/job/memory.stat", "inactive_file 0\n"}});
  check("16 GiB cgroup cap with 15 GiB current", 1ull << 30);

  fixture({{"/sys/fs/cgroup/team/job/memory.max", "17179869184\n"},
           {"/sys/fs/cgroup/team/job/memory.current", "16106127360\n"},
           {"/sys/fs/cgroup/team/job/memory.stat", "inactive_file 1073741824\n"}});
  check("inactive file adds 1 GiB reclaimable", 2ull << 30);

  fixture({{"/sys/fs/cgroup/team/job/memory.max", "17179869184\n"},
           {"/sys/fs/cgroup/team/job/memory.current", "16106127360\n"},
           {"/sys/fs/cgroup/team/job/memory.stat", "inactive_file 0\n"},
           {"/sys/fs/cgroup/team/memory.max", "8589934592\n"},
           {"/sys/fs/cgroup/team/memory.current", "8053063680\n"},
           {"/sys/fs/cgroup/team/memory.stat", "inactive_file 0\n"}});
  check("8 GiB ancestor with 7.5 GiB current", 512ull << 20);

  files.clear();
  files.emplace_back("/proc/meminfo", kMeminfo);
  files.emplace_back("/proc/self/cgroup", "1:name=systemd:/team/job\n");
  check("no unified cgroup preserves host availability", 15ull << 30);

  std::printf("cgroupmemoryproctest: %s\n", failures ? "FAIL" : "PASS");
  return failures ? 1 : 0;
}
