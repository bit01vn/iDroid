// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

namespace idroid::platform::domain::policies {

struct JetsamCapacityWindow {
  long total_kb;
  long available_kb;
};

class JetsamCapacityPolicy {
 public:
  static constexpr JetsamCapacityWindow select_host_policy_window(
      long host_window_total_kb,
      long host_window_available_kb,
      long guest_scaled_total_kb,
      long guest_scaled_available_kb) noexcept {
    if (host_window_total_kb > 0 && host_window_available_kb >= 0 &&
        host_window_available_kb <= host_window_total_kb) {
      return {host_window_total_kb, host_window_available_kb};
    }
    return {guest_scaled_total_kb, guest_scaled_available_kb};
  }

  static constexpr JetsamCapacityWindow select_guest_reporting_window(
      long guest_scaled_total_kb,
      long guest_scaled_available_kb) noexcept {
    return {guest_scaled_total_kb, guest_scaled_available_kb};
  }
};

}  // namespace idroid::platform::domain::policies
