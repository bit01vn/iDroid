// SPDX-License-Identifier: GPL-3.0-or-later

#include "platform/domain/policies/exec_priority_policy.hpp"

#include <cassert>

namespace {

using idroid::platform::domain::policies::ExecPriorityPolicy;

void test_boot_critical_ui_hosts_not_demoted() {
  constexpr const char* kChronod =
      "/System/Library/PrivateFrameworks/ChronoCore.framework/Support/chronod";
  constexpr const char* kPosterBoard =
      "/System/Library/CoreServices/PosterBoard.app/PosterBoard";

  assert(ExecPriorityPolicy::is_boot_critical_ui_host_path(kChronod));
  assert(ExecPriorityPolicy::is_boot_critical_ui_host_path(kPosterBoard));
  assert(ExecPriorityPolicy::should_override_efficiency_cluster(kChronod, false, false));
  assert(ExecPriorityPolicy::should_override_efficiency_cluster(kPosterBoard, false, false));

  assert(!ExecPriorityPolicy::should_apply_background_nice(
      kChronod, true, false, false, false, false));
  assert(!ExecPriorityPolicy::should_apply_background_nice(
      kPosterBoard, true, false, false, false, false));
}

void test_core_protected_daemons_not_demoted() {
  constexpr const char* kPaths[] = {
      "/usr/libexec/trustd",
      "/usr/libexec/UserEventAgent",
      "/usr/sbin/audiomxd",
      "/usr/libexec/PerfPowerServices",
  };
  for (const char* path : kPaths) {
    assert(!ExecPriorityPolicy::should_apply_background_nice(
        path, true, false, false, true, false));
  }
}

void test_boot_protected_ui_extensions_not_demoted() {
  constexpr const char* kPaths[] = {
      "/System/Library/PrivateFrameworks/PosterBoard.framework/PlugIns/MercuryPosterExtension.appex/MercuryPosterExtension",
      "/Applications/Stocks.app/PlugIns/StocksWidget.appex/StocksWidget",
      "/System/Library/Frameworks/Photos.framework/PlugIns/PhotosPosterProvider.appex/PhotosPosterProvider",
  };
  for (const char* path : kPaths) {
    assert(!ExecPriorityPolicy::should_apply_background_nice(
        path, false, false, false, false, true));
    assert(!ExecPriorityPolicy::should_apply_background_nice(
        path, true, false, false, false, true));
  }
}

void test_non_core_background_daemons_still_demoted() {
  constexpr const char* kPaths[] = {
      "/System/Library/PrivateFrameworks/MediaAnalysis.framework/Support/mediaanalysisd",
      "/System/Library/PrivateFrameworks/SpotlightKnowledge.framework/Support/spotlightknowledged",
      "/usr/libexec/asd",
      "/usr/libexec/duetexpertd",
  };
  for (const char* path : kPaths) {
    assert(ExecPriorityPolicy::should_apply_background_nice(
        path, true, false, false, false, false));
  }
}

void test_non_ui_appex_still_demoted() {
  constexpr const char* kPath =
      "/Applications/MobileSlideShow.app/PlugIns/PhotosFileProvider.appex/PhotosFileProvider";
  assert(ExecPriorityPolicy::should_apply_background_nice(
      kPath, false, false, false, false, false));
}

void test_p_matched_and_spawned_as_app_never_demoted() {
  constexpr const char* kPath = "/usr/libexec/mediaanalysisd";
  assert(!ExecPriorityPolicy::should_apply_background_nice(
      kPath, true, true, false, false, false));
  assert(!ExecPriorityPolicy::should_apply_background_nice(
      kPath, true, false, true, false, false));
}

}  // namespace

int main() {
  test_boot_critical_ui_hosts_not_demoted();
  test_core_protected_daemons_not_demoted();
  test_boot_protected_ui_extensions_not_demoted();
  test_non_core_background_daemons_still_demoted();
  test_non_ui_appex_still_demoted();
  test_p_matched_and_spawned_as_app_never_demoted();
  return 0;
}
