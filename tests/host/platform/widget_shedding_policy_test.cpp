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

  return 0;
}
