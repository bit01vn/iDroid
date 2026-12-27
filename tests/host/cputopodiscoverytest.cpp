// SPDX-License-Identifier: GPL-3.0-or-later

// Exercise sysfs discovery, including hosts with more than sixteen policies.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dirent.h>
#include <filesystem>
#include <fstream>
#include <string>
#include <unistd.h>
#include <sched.h>

static std::string topology_root;

static std::string topology_path(const char* path) {
  constexpr const char* prefix = "/sys/devices/system/cpu";
  if (std::strncmp(path, prefix, std::strlen(prefix)) == 0)
    return topology_root + (path + std::strlen(prefix));
  return path;
}

static FILE* topology_fopen(const char* path, const char* mode) {
  return std::fopen(topology_path(path).c_str(), mode);
}

static DIR* topology_opendir(const char* path) {
  return ::opendir(topology_path(path).c_str());
}

static long topology_sysconf(int name) {
  return name == _SC_NPROCESSORS_CONF ? 20 : ::sysconf(name);
}

#define fopen topology_fopen
#define opendir topology_opendir
#define sysconf topology_sysconf
#include "../../kernel/cpu_topo.h"
#undef fopen
#undef opendir
#undef sysconf

namespace idroid {
void logf(const char*, ...) {}
}

int main() {
  char directory[] = "/tmp/idroid-topology-XXXXXX";
  if (!mkdtemp(directory)) return 2;
  topology_root = directory;
  std::ofstream(topology_root + "/online") << "0-19\n";
  for (int cpu = 0; cpu < 20; ++cpu) {
    const auto policy = topology_root + "/cpufreq/policy" + std::to_string(cpu);
    std::filesystem::create_directories(policy);
    std::ofstream(policy + "/related_cpus") << cpu << '\n';
    std::ofstream(policy + "/cpuinfo_max_freq") << (cpu < 12 ? 4800000 : 3500000) << '\n';
    std::ofstream(policy + "/scaling_max_freq") << (cpu < 12 ? 4800000 : 3500000) << '\n';
  }
  idroid::cpu_topo::init();
  const auto& result = idroid::cpu_topo::info();
  bool correct = result.heterogeneous && result.total == 20 &&
      result.p_cpus == 12 && result.e_cpus == 8;
  for (int cpu = 0; cpu < CPU_SETSIZE; ++cpu) {
    correct &= bool(CPU_ISSET(cpu, &result.p_mask)) == (cpu < 12);
    correct &= bool(CPU_ISSET(cpu, &result.e_mask)) == (cpu >= 12 && cpu < 20);
  }
  std::filesystem::remove_all(topology_root);
  std::printf("%s discovery of twenty policies: %d P, %d E\n",
      correct ? "ok" : "FAIL", result.p_cpus, result.e_cpus);
  return correct ? 0 : 1;
}
