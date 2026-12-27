// SPDX-License-Identifier: GPL-3.0-or-later

// Firmware-free tests of the actual pressure scan. Link with --wrap=kill,
// --wrap=fopen and --wrap=clock_gettime: the fixture can never kill a real host
// process, does not depend on host RAM pressure, and does not wait between scans.
#include "../../kernel/proc.cpp"

#include <cstdarg>

namespace {
int64_t sample_time = 1000000000000LL;
int32_t killed[32]{};
int kill_count = 0;
int kill_probes = 0;
int memory_samples = 0;
int lock_count = 0;
int lock_depth = 0;
void (*lock_callback)() = nullptr;
long available_kilobytes = 3520000;
}

namespace idroid {
void logf(const char* format, ...) {
  va_list arguments;
  va_start(arguments, format);
  vfprintf(stderr, format, arguments);
  va_end(arguments);
  fputc('\n', stderr);
}
namespace identity {
bool mac() { return false; }
uint64_t physical_memory_bytes() { return 16ull << 30; }
}
namespace shm {
// Single-threaded policy fixture. The callback models a RunningBoard update
// after the scan releases its snapshot lock and before selection revalidates.
void Lock::lock() {
  ++lock_count;
  ++lock_depth;
  if (lock_callback) lock_callback();
}
void Lock::unlock() { --lock_depth; }
}  // namespace shm
}  // namespace idroid

extern "C" int __wrap_kill(pid_t process, int signal) {
  if (!signal) { ++kill_probes; return 0; }
  if (signal != SIGKILL || kill_count >= 32) abort();
  killed[kill_count++] = process;
  return 0;
}

extern "C" FILE* __real_fopen(const char*, const char*);
extern "C" FILE* __wrap_fopen(const char* path, const char* mode) {
  if (strcmp(path, "/proc/meminfo")) return __real_fopen(path, mode);
  ++memory_samples;
  static char memory[256];
  int length = snprintf(memory, sizeof memory, "MemTotal: 16000000 kB\nMemAvailable: %ld kB\n"
                        "SwapTotal: 16000000 kB\nSwapFree: 12000000 kB\n", available_kilobytes);
  return fmemopen(memory, static_cast<size_t>(length), "r");
}

extern "C" int __real_clock_gettime(clockid_t, timespec*);
extern "C" int __wrap_clock_gettime(clockid_t clock, timespec* result) {
  if (clock != CLOCK_MONOTONIC) return __real_clock_gettime(clock, result);
  result->tv_sec = sample_time / 1000000000LL;
  result->tv_nsec = sample_time % 1000000000LL;
  return 0;
}

namespace {
namespace process = idroid::proc;
process::Table table{};
int failures = 0;

void prepare(unsigned scenario) {
  memset(static_cast<void*>(&table), 0, sizeof table);
  process::g = &table;
  process::g_self = 0;
  table.procs[0].pid = 1;
  table.pressure.store({22, false});
  for (int index = 1; index <= 17; ++index) {
    auto& candidate = table.procs[index];
    candidate.used = true;
    candidate.pid = index + 100;
    candidate.host_pid = index + 10000;
    candidate.memstat.state = process::MemoryStatus::kEffectiveInit;
    candidate.memstat.effective_priority = 180;
    snprintf(candidate.path, sizeof candidate.path,
             "/Applications/Fixture.app/PlugIns/WidgetCase%u-%d.appex/WidgetCase%u-%d",
             scenario, index, scenario, index);
  }
  kill_count = memory_samples = lock_count = lock_depth = 0;
  lock_callback = nullptr;
  available_kilobytes = 3520000;
  sample_time += 1000000000LL;
}

void expect(const char* name, int32_t host, int expected_kills = 1) {
  process::shed_under_pressure();
  bool passed = memory_samples == 1 && kill_count == expected_kills && killed[0] == host && !lock_depth;
  if (!passed) ++failures;
  printf("%s: %s (samples=%d kills=%d chosen=%d expected=%d)\n",
         passed ? "PASS" : "FAIL", name, memory_samples, kill_count,
         kill_count ? killed[0] : -1, host);
}

void promote_snapshotted_idle_widget() {
  // #1 counts live extensions, #2 snapshots candidates, #3 revalidates
  // the first selection. Promotion happens at that precise boundary.
  if (lock_count == 3) {
    table.procs[2].memstat.effective_priority = 200;
    table.procs[2].memstat.assertion_priority = 200;
    table.procs[2].memstat.state |= process::MemoryStatus::kPriorityAssertion;
  }
}
}  // namespace

int main() {
  // Fail before any pressure scan if the kill linker wrapper was omitted.
  // Signal zero probes only this test process and cannot terminate anything.
  if (::kill(getpid(), 0) || kill_probes != 1) {
    fprintf(stderr, "missing --wrap=kill; refusing to run pressure scan\n");
    return 2;
  }
  prepare(0);
  table.procs[1].memstat.effective_priority = 90;
  table.procs[2].memstat.effective_priority = 0;
  table.procs[3].memstat.effective_priority = 30;
  expect("idle widget precedes older active widget", 10002);

  prepare(1);
  table.procs[1].memstat.effective_priority = 30;
  table.procs[2].memstat.effective_priority = 30;
  expect("equal priority preserves existing process order", 10001);

  prepare(2);
  table.procs[1].memstat.effective_priority = 0;
  table.procs[2].memstat.effective_priority = -2;
  expect("signed priority never wraps behind positive bands", 10002);

  prepare(3);
  table.procs[1].memstat.effective_priority = 90;
  table.procs[2].memstat.effective_priority = 0;
  table.procs[3].memstat.effective_priority = 30;
  lock_callback = promote_snapshotted_idle_widget;
  expect("concurrent priority promotion invalidates stale eviction", 10003);

  prepare(4);
  table.procs[1].memstat.state = 0;
  table.procs[1].memstat.effective_priority = -200;
  table.procs[2].memstat.effective_priority = 30;
  expect("uninitialized effective band retains default priority", 10002);

  prepare(5);
  available_kilobytes = 800000;  // Severe existing policy: budget 16, unchanged.
  auto& webkit = table.procs[18];
  webkit.used = true;
  webkit.pid = 118;
  webkit.host_pid = 10018;
  webkit.memstat.state = process::MemoryStatus::kEffectiveInit;
  webkit.memstat.effective_priority = -2;
  snprintf(webkit.path, sizeof webkit.path,
           "/System/Library/Extensions/com.apple.WebKit.WebContent.appex/com.apple.WebKit.WebContent");
  expect("existing tier precedence and severe batch budget remain intact", 10001, 16);

  // 4 GiB device at 28% available (1,182,735 of 4,194,304 KiB) must not shed widgets/posters.
  const auto levels_4g = process::shed_levels(4194304);
  const int budget_4g_28pct = process::shed_budget(4194304, 1182735, 4194304, 4194304, 12);
  if (levels_4g.ondemand_pct > 18 || budget_4g_28pct != 0) {
    printf("FAIL: 4 GiB device over-sheds at 28%% avail (ondemand_pct=%ld budget=%d)\n",
           levels_4g.ondemand_pct, budget_4g_28pct);
    ++failures;
  } else {
    printf("PASS: 4 GiB device preserves widgets at 28%% avail (ondemand_pct=%ld budget=%d)\n",
           levels_4g.ondemand_pct, budget_4g_28pct);
  }

  return failures ? 1 : 0;
}
