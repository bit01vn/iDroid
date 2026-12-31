// SPDX-License-Identifier: GPL-3.0-or-later

#ifndef IDROID_PLATFORM_DOMAIN_POLICIES_EXEC_PRIORITY_POLICY_HPP
#define IDROID_PLATFORM_DOMAIN_POLICIES_EXEC_PRIORITY_POLICY_HPP

#include <string_view>

namespace idroid::platform::domain::policies {

class ExecPriorityPolicy final {
 public:
  static constexpr bool is_boot_critical_ui_host_path(std::string_view path) noexcept {
    const std::size_t slash = path.find_last_of('/');
    const std::string_view basename =
        (slash == std::string_view::npos) ? path : path.substr(slash + 1);
    return basename == "chronod" || basename == "PosterBoard";
  }

  static constexpr bool should_override_efficiency_cluster(std::string_view path,
                                                           bool p_matched,
                                                           bool spawned_as_app) noexcept {
    return !p_matched && !spawned_as_app && is_boot_critical_ui_host_path(path);
  }

  static constexpr bool should_apply_background_nice(
      std::string_view path,
      bool efficiency_cluster,
      bool p_matched,
      bool spawned_as_app,
      bool is_protected_core_daemon,
      bool is_boot_protected_ui_extension) noexcept {
    if (p_matched || spawned_as_app || is_protected_core_daemon ||
        is_boot_protected_ui_extension || is_boot_critical_ui_host_path(path)) {
      return false;
    }
    return efficiency_cluster || path.find(".appex/") != std::string_view::npos;
  }
};

}  // namespace idroid::platform::domain::policies

#endif  // IDROID_PLATFORM_DOMAIN_POLICIES_EXEC_PRIORITY_POLICY_HPP
