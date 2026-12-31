// SPDX-License-Identifier: GPL-3.0-or-later

#include <cassert>
#include "widget_shedding_policy.h"

int main() {
  using idroid::kernel::WidgetSheddingPolicy;

  // Before 120s with pct = 30 (non-severe): both return false.
  assert(!WidgetSheddingPolicy::allow_early_appex_shed(60'000'000'000LL, 30));
  assert(!WidgetSheddingPolicy::allow_widget_renderer_shed(60'000'000'000LL, 30));

  // Before 120s with pct = 5 (severe): both return true.
  assert(WidgetSheddingPolicy::allow_early_appex_shed(60'000'000'000LL, 5));
  assert(WidgetSheddingPolicy::allow_widget_renderer_shed(60'000'000'000LL, 5));

  // At >= 120s with pct = 30: both return true.
  assert(WidgetSheddingPolicy::allow_early_appex_shed(120'000'000'000LL, 30));
  assert(WidgetSheddingPolicy::allow_widget_renderer_shed(120'000'000'000LL, 30));

  // is_widget_renderer_path checks basename starts with WidgetRenderer_.
  assert(WidgetSheddingPolicy::is_widget_renderer_path(
      "/Applications/WidgetRenderer_Default.app/WidgetRenderer_Default"));
  assert(!WidgetSheddingPolicy::is_widget_renderer_path("/usr/libexec/other"));

  // is_boot_protected_ui_extension_path matches Home/Lock Screen UI extensions.
  assert(WidgetSheddingPolicy::is_boot_protected_ui_extension_path(
      "/System/Library/ExtensionKit/Extensions/MercuryPosterExtension.appex/MercuryPosterExtension"));
  assert(WidgetSheddingPolicy::is_boot_protected_ui_extension_path(
      "/System/Library/ExtensionKit/Extensions/PhotosPosterProvider.appex/PhotosPosterProvider"));
  assert(WidgetSheddingPolicy::is_boot_protected_ui_extension_path(
      "/Applications/Stocks.app/PlugIns/StocksWidget.appex/StocksWidget"));
  assert(WidgetSheddingPolicy::is_boot_protected_ui_extension_path(
      "/Applications/MobileTimer.app/PlugIns/WorldClockWidget.appex/WorldClockWidget"));
  assert(WidgetSheddingPolicy::is_boot_protected_ui_extension_path(
      "/Applications/Maps.app/PlugIns/GeneralMapsWidget.appex/GeneralMapsWidget"));
  assert(WidgetSheddingPolicy::is_boot_protected_ui_extension_path(
      "/Applications/FindMy.app/PlugIns/FindMyWidgetItems.appex/FindMyWidgetItems"));
  assert(WidgetSheddingPolicy::is_boot_protected_ui_extension_path(
      "/System/Library/PrivateFrameworks/Wallpaper.framework/PlugIns/Wallpaper.appex/Wallpaper"));
  assert(WidgetSheddingPolicy::is_boot_protected_ui_extension_path(
      "/Applications/Clock.app/PlugIns/ClockComplication.appex/ClockComplication"));

  // Non-UI .appex/, WebKit helpers, and regular daemons are not protected.
  assert(!WidgetSheddingPolicy::is_boot_protected_ui_extension_path(
      "/System/Library/Frameworks/Photos.framework/PlugIns/PhotosFileProvider.appex/PhotosFileProvider"));
  assert(!WidgetSheddingPolicy::is_boot_protected_ui_extension_path(
      "/System/Library/Frameworks/WebKit.framework/XPCServices/com.apple.WebKit.WebContent.appex/com.apple.WebKit.WebContent"));
  assert(!WidgetSheddingPolicy::is_boot_protected_ui_extension_path(
      "/System/Library/Frameworks/WebKit.framework/XPCServices/com.apple.WebKit.Networking.appex/com.apple.WebKit.Networking"));
  assert(!WidgetSheddingPolicy::is_boot_protected_ui_extension_path(
      "/System/Library/Frameworks/WebKit.framework/XPCServices/com.apple.WebKit.GPU.appex/com.apple.WebKit.GPU"));
  assert(!WidgetSheddingPolicy::is_boot_protected_ui_extension_path("/usr/libexec/profiled"));

  // should_defer_victim_during_boot: during 120s boot grace, defer UI extensions when pct >= critical_pct.
  constexpr int64_t kUptime45s = 45'000'000'000LL;
  constexpr int64_t kUptime120s = 120'000'000'000LL;
  constexpr long kCriticalPct = 5;
  constexpr const char* kMercuryPoster =
      "/System/Library/ExtensionKit/Extensions/MercuryPosterExtension.appex/MercuryPosterExtension";
  constexpr const char* kStocksWidget =
      "/Applications/Stocks.app/PlugIns/StocksWidget.appex/StocksWidget";

  assert(WidgetSheddingPolicy::should_defer_victim_during_boot(kMercuryPoster, kUptime45s, 14, kCriticalPct));
  assert(WidgetSheddingPolicy::should_defer_victim_during_boot(kMercuryPoster, kUptime45s, 11, kCriticalPct));
  assert(WidgetSheddingPolicy::should_defer_victim_during_boot(kStocksWidget, kUptime45s, 8, kCriticalPct));
  assert(WidgetSheddingPolicy::should_defer_victim_during_boot(kStocksWidget, kUptime45s, 5, kCriticalPct));

  // Imminent OOM safety valve: allow shedding when pct < critical_pct.
  assert(!WidgetSheddingPolicy::should_defer_victim_during_boot(kMercuryPoster, kUptime45s, 4, kCriticalPct));
  assert(!WidgetSheddingPolicy::should_defer_victim_during_boot(kStocksWidget, kUptime45s, 4, kCriticalPct));

  // Post-boot (>= 120s): never defer.
  assert(!WidgetSheddingPolicy::should_defer_victim_during_boot(kMercuryPoster, kUptime120s, 14, kCriticalPct));
  assert(!WidgetSheddingPolicy::should_defer_victim_during_boot(kStocksWidget, kUptime120s, 14, kCriticalPct));

  // Non-UI daemons and non-UI appexes are never deferred.
  assert(!WidgetSheddingPolicy::should_defer_victim_during_boot("/usr/libexec/profiled", kUptime45s, 14, kCriticalPct));
  assert(!WidgetSheddingPolicy::should_defer_victim_during_boot(
      "/System/Library/Frameworks/Photos.framework/PlugIns/PhotosFileProvider.appex/PhotosFileProvider",
      kUptime45s, 14, kCriticalPct));

  return 0;
}
