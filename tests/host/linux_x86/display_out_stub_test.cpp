// SPDX-License-Identifier: GPL-3.0-or-later
// The non-Android presenter exposes the host interface while remaining a no-op.
#include "display_out.hpp"

#include <cassert>
#include <chrono>

static void log_line(const char*, ...) {}
static void showing_changed(void* context, bool, bool) {
  *static_cast<bool*>(context) = true;
}

int main() {
  DisplayOut display(log_line);
  bool callback_called = false;
  bool still_hidden = true;
  display.set_showing_callback(showing_changed, &callback_called);
  assert(display.showing());
  assert(display.wait_until_showing(std::chrono::milliseconds(1), &still_hidden));
  assert(!still_hidden);
  assert(!display.defers_color());
  display.note_presented(1, 0, DisplayColorState{});
  assert(!callback_called);
  return 0;
}
