// SPDX-License-Identifier: GPL-3.0-or-later
#include "platform/domain/policies/jetsam_capacity_policy.hpp"

#include <cassert>

namespace {

using idroid::platform::domain::policies::JetsamCapacityPolicy;
using idroid::platform::domain::policies::JetsamCapacityWindow;

void test_preserves_16gib_host_window_over_4gib_guest_scaling() {
  constexpr long kHost16GiBTotalKb = 16L * 1024L * 1024L;
  constexpr long kHost16GiBAvailKb = 1760L * 1024L;  // ~1.72 GiB free
  constexpr long kGuest4GiBTotalKb = 4L * 1024L * 1024L;
  constexpr long kGuest4GiBAvailKb = 440L * 1024L;

  const JetsamCapacityWindow policy_window = JetsamCapacityPolicy::select_host_policy_window(
      kHost16GiBTotalKb, kHost16GiBAvailKb, kGuest4GiBTotalKb, kGuest4GiBAvailKb);
  assert(policy_window.total_kb == kHost16GiBTotalKb);
  assert(policy_window.available_kb == kHost16GiBAvailKb);

  const JetsamCapacityWindow guest_window =
      JetsamCapacityPolicy::select_guest_reporting_window(kGuest4GiBTotalKb, kGuest4GiBAvailKb);
  assert(guest_window.total_kb == kGuest4GiBTotalKb);
  assert(guest_window.available_kb == kGuest4GiBAvailKb);
}

void test_genuine_4gib_host_stays_4gib() {
  constexpr long kHost4GiBTotalKb = 4L * 1024L * 1024L;
  constexpr long kHost4GiBAvailKb = 1024L * 1024L;

  const JetsamCapacityWindow policy_window = JetsamCapacityPolicy::select_host_policy_window(
      kHost4GiBTotalKb, kHost4GiBAvailKb, kHost4GiBTotalKb, kHost4GiBAvailKb);
  assert(policy_window.total_kb == kHost4GiBTotalKb);
  assert(policy_window.available_kb == kHost4GiBAvailKb);
}

void test_invalid_or_negative_host_window_falls_back_to_guest_scaled() {
  constexpr long kGuestTotalKb = 4L * 1024L * 1024L;
  constexpr long kGuestAvailKb = 1500L * 1024L;

  const JetsamCapacityWindow zero_total =
      JetsamCapacityPolicy::select_host_policy_window(0, 1024, kGuestTotalKb, kGuestAvailKb);
  assert(zero_total.total_kb == kGuestTotalKb);
  assert(zero_total.available_kb == kGuestAvailKb);

  const JetsamCapacityWindow negative_total =
      JetsamCapacityPolicy::select_host_policy_window(-100, 1024, kGuestTotalKb, kGuestAvailKb);
  assert(negative_total.total_kb == kGuestTotalKb);
  assert(negative_total.available_kb == kGuestAvailKb);

  const JetsamCapacityWindow negative_avail =
      JetsamCapacityPolicy::select_host_policy_window(8L * 1024L * 1024L, -1, kGuestTotalKb,
                                                     kGuestAvailKb);
  assert(negative_avail.total_kb == kGuestTotalKb);
  assert(negative_avail.available_kb == kGuestAvailKb);
}

void test_available_exceeding_total_falls_back_to_guest_scaled() {
  constexpr long kHostTotalKb = 8L * 1024L * 1024L;
  constexpr long kHostAvailKb = kHostTotalKb + 1;
  constexpr long kGuestTotalKb = 4L * 1024L * 1024L;
  constexpr long kGuestAvailKb = 2L * 1024L * 1024L;

  const JetsamCapacityWindow policy_window = JetsamCapacityPolicy::select_host_policy_window(
      kHostTotalKb, kHostAvailKb, kGuestTotalKb, kGuestAvailKb);
  assert(policy_window.total_kb == kGuestTotalKb);
  assert(policy_window.available_kb == kGuestAvailKb);
}

}  // namespace

int main() {
  test_preserves_16gib_host_window_over_4gib_guest_scaling();
  test_genuine_4gib_host_stays_4gib();
  test_invalid_or_negative_host_window_falls_back_to_guest_scaled();
  test_available_exceeding_total_falls_back_to_guest_scaled();
  return 0;
}
