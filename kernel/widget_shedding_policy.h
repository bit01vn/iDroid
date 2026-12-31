// SPDX-License-Identifier: GPL-3.0-or-later

#pragma once

#include <cstdint>
#include <string_view>

namespace idroid::kernel {

/// Policy governing widget-related process shedding during the boot grace window.
struct WidgetSheddingPolicy {
  /// 120s boot grace window covering T0 -> T3 widget initialization.
  static constexpr int64_t kWidgetBootGraceNs = 120000000000LL;
  static constexpr long kSeverePressurePct = 10;

  static constexpr bool allow_early_appex_shed(int64_t uptime_ns, long pct) noexcept {
    return !(uptime_ns < kWidgetBootGraceNs && pct >= kSeverePressurePct);
  }

  static constexpr bool allow_widget_renderer_shed(int64_t uptime_ns, long pct) noexcept {
    return !(uptime_ns < kWidgetBootGraceNs && pct >= kSeverePressurePct);
  }

  static constexpr bool is_widget_renderer_path(std::string_view path) noexcept {
    const auto slash = path.rfind('/');
    const std::string_view base = (slash == std::string_view::npos) ? path : path.substr(slash + 1);
    return base.starts_with("WidgetRenderer_");
  }

  static constexpr bool is_boot_protected_ui_extension_path(std::string_view path) noexcept {
    constexpr std::string_view kAppexMarker = ".appex/";
    const auto appex_pos = path.find(kAppexMarker);
    if (appex_pos == std::string_view::npos) return false;
    if (path.find("com.apple.WebKit.WebContent") != std::string_view::npos ||
        path.find("com.apple.WebKit.Networking") != std::string_view::npos ||
        path.find("com.apple.WebKit.GPU") != std::string_view::npos) {
      return false;
    }
    const auto slash = path.rfind('/', appex_pos);
    const std::string_view bundle_name =
        (slash == std::string_view::npos) ? path.substr(0, appex_pos)
                                          : path.substr(slash + 1, appex_pos - slash - 1);
    return bundle_name.find("Widget") != std::string_view::npos ||
           bundle_name.find("Poster") != std::string_view::npos ||
           bundle_name.find("Wallpaper") != std::string_view::npos ||
           bundle_name.find("Complication") != std::string_view::npos;
  }

  static constexpr bool allow_boot_protected_ui_extension_shed(int64_t uptime_ns, long pct,
                                                               long critical_pct) noexcept {
    if (uptime_ns < kWidgetBootGraceNs) return pct < critical_pct;
    return true;
  }

  static constexpr bool should_defer_victim_during_boot(std::string_view path, int64_t uptime_ns,
                                                        long pct, long critical_pct) noexcept {
    return is_boot_protected_ui_extension_path(path) &&
           !allow_boot_protected_ui_extension_shed(uptime_ns, pct, critical_pct);
  }
};

}  // namespace idroid::kernel
