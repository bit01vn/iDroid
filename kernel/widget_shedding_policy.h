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
};

}  // namespace idroid::kernel
