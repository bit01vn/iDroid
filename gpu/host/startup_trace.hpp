// SPDX-License-Identifier: GPL-3.0-or-later

// Opt-in bounded startup milestone ledger on CLOCK_MONOTONIC.
// Default OFF: zero clocks, allocations, or logging when disabled.
#pragma once
#include <atomic>
#include <cstdint>

class StartupTrace {
 public:
  enum Stage {
    ProcessEntry,
    DeviceCreateStart,
    DeviceReady,
    FirstClientOpen,
    FirstPipelineRequest,
    FirstPipelineReady,
    FirstSubmitAccepted,
    FirstCompletion,
    FirstScanoutOk,
    Count
  };
  using Now = uint64_t (*)();
  using Say = void (*)(const char*, ...);

  StartupTrace(Say say, Now now) : say_(say), now_(now) {}

  void enable() { enabled_.store(true, std::memory_order_relaxed); }
  bool enabled() const { return enabled_.load(std::memory_order_relaxed); }

  void mark(Stage stage, const char* detail = nullptr) {
    if (!enabled_.load(std::memory_order_relaxed)) return;
    if (stage < 0 || stage >= Count) return;
    if (!seen_[stage].exchange(true, std::memory_order_relaxed)) {
      const uint64_t ns = now_();
      if (detail && detail[0]) {
        say_("startup: milestone=%s monotonic_ns=%llu detail=%s",
             stage_name(stage), static_cast<unsigned long long>(ns), detail);
      } else {
        say_("startup: milestone=%s monotonic_ns=%llu",
             stage_name(stage), static_cast<unsigned long long>(ns));
      }
    }
  }

 private:
  static const char* stage_name(Stage stage) {
    switch (stage) {
      case ProcessEntry: return "process_entry";
      case DeviceCreateStart: return "device_create_start";
      case DeviceReady: return "device_ready";
      case FirstClientOpen: return "first_client_open";
      case FirstPipelineRequest: return "first_pipeline_request";
      case FirstPipelineReady: return "first_pipeline_ready";
      case FirstSubmitAccepted: return "first_submit_accepted";
      case FirstCompletion: return "first_completion";
      case FirstScanoutOk: return "first_scanout_ok";
      default: return "unknown";
    }
  }

  Say say_;
  Now now_;
  std::atomic<bool> enabled_{false};
  std::atomic<bool> seen_[Count]{};
};
