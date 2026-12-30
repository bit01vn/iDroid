// SPDX-License-Identifier: GPL-3.0-or-later

#include <cstdio>
#include <map>
#include <string>

#include "../../kernel/cgroup_memory.h"

using namespace idroid::cgroup_memory;

namespace {
int fails;
void check(bool ok, const char* what) {
  printf("  %-54s %s\n", what, ok ? "ok" : "FAIL");
  if (!ok) ++fails;
}

struct Fixture {
  std::map<std::string, std::string> files;
  ReadFile reader() {
    return [this](const std::string& path, std::string* contents) {
      auto it = files.find(path);
      if (it == files.end()) return false;
      *contents = it->second;
      return true;
    };
  }
  void node(const std::string& path, const std::string& max,
            const std::string& current, const std::string& stat = "inactive_file 0\n") {
    files[path + "/memory.max"] = max;
    files[path + "/memory.current"] = current;
    files[path + "/memory.stat"] = stat;
  }
};

constexpr uint64_t GiB = 1024ull * 1024 * 1024;
constexpr const char* root = "/fixture/cgroup";
constexpr uint64_t host_total = 32 * GiB;
constexpr uint64_t host_avail = 15 * GiB;
}

int main() {
  Fixture f;
  f.node("/fixture/cgroup/team/job", "17179869184", "15900000000");
  auto r = idroid::cgroup_memory::sample(host_total, host_avail, "0::/team/job\n", root, f.reader());
  check(r.known && r.limited && r.total_bytes == 16 * GiB &&
        r.available_bytes == 17179869184ull - 15900000000ull,
        "16 GiB leaf cap constrains host availability");

  f.node("/fixture/cgroup/team", "10737418240", "10000000000");
  r = idroid::cgroup_memory::sample(host_total, host_avail, "0::/team/job\n", root, f.reader());
  check(r.known && r.total_bytes == 10 * GiB &&
        r.available_bytes == 737418240ull, "stricter ancestor wins");

  f.node("/fixture/cgroup/team/job", "max", "15900000000");
  r = idroid::cgroup_memory::sample(host_total, host_avail, "0::/team/job\n", root, f.reader());
  check(r.known && r.total_bytes == 10 * GiB, "unlimited leaf uses finite ancestor");

  f.node("/fixture/cgroup/team", "max", "0");
  f.node("/fixture/cgroup/team/job", "1000", "1200");
  r = idroid::cgroup_memory::sample(host_total, host_avail, "0::/team/job\n", root, f.reader());
  check(r.known && r.available_bytes == 0, "current above limit saturates headroom");

  f.node("/fixture/cgroup/team/job", "10000", "9000", "anon 8000\ninactive_file 4000\n");
  r = idroid::cgroup_memory::sample(host_total, host_avail, "0::/team/job\n", root, f.reader());
  check(r.available_bytes == 5000, "inactive file counts as bounded reclaimable headroom");
  f.node("/fixture/cgroup/team/job", "16000", "20000", "inactive_file 6000\n");
  r = idroid::cgroup_memory::sample(host_total, host_avail, "0::/team/job\n", root, f.reader());
  check(r.available_bytes == 2000, "over-limit usage subtracts reclaimable before headroom");

  Fixture empty;
  r = idroid::cgroup_memory::sample(host_total, host_avail, "0::/team/job\n", root, empty.reader());
  check(!r.known && !r.limited && r.total_bytes == host_total &&
        r.available_bytes == host_avail, "missing files preserve host values");
  r = idroid::cgroup_memory::sample(host_total, host_avail, "1:name=systemd:/team/job\n", root, empty.reader());
  check(!r.known && r.available_bytes == host_avail, "no cgroup v2 preserves host values");

  f.node("/fixture/cgroup/team/job", "12x", "3");
  r = idroid::cgroup_memory::sample(host_total, host_avail, "0::/team/job\n", root, f.reader());
  check(!r.known && r.total_bytes == host_total, "malformed limit ignored safely");
  r = idroid::cgroup_memory::sample(host_total, host_avail, "0::/../escape\n", root, f.reader());
  check(!r.known && r.total_bytes == host_total, "parent traversal rejected");

  printf("cgroupmemorytest: %s\n", fails ? "FAIL" : "PASS");
  return fails ? 1 : 0;
}
