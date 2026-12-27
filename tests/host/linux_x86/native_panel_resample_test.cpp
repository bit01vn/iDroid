// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <cstdio>
#include <vector>

#include "../../../tools/panel/bilinear_row.h"

int main() {
  unsigned random_state = 0x12345678;
  const auto random = [&]() {
    random_state ^= random_state << 13;
    random_state ^= random_state >> 17;
    random_state ^= random_state << 5;
    return random_state;
  };
  unsigned cases = 0;
  for (const unsigned source_width : {1u, 2u, 17u, 721u, 1488u}) {
    std::vector<uint8_t> first(source_width * 4), second(source_width * 4);
    for (auto& value : first) value = random();
    for (auto& value : second) value = random();
    for (const unsigned width : {1u, 2u, 3u, 15u, 16u, 17u, 719u, 720u}) {
      std::array<unsigned, 720> left{}, right{}, weight{};
      for (unsigned x = 0; x < width; ++x) {
        left[x] = random() % source_width;
        right[x] = std::min(left[x] + 1, source_width - 1);
        weight[x] = random() % 257;
      }
      left[0] = right[0] = source_width - 1;
      weight[0] = 256;
      for (const unsigned vertical : {0u, 1u, 127u, 128u, 255u, 256u}) {
        std::array<uint8_t, 720 * 3 + 32> expected, actual;
        expected.fill(0xa5);
        actual.fill(0xa5);
        idroid::panel::bilinear_row_scalar(expected.data() + 16, first.data(), second.data(),
            left.data(), right.data(), weight.data(), vertical, width);
        idroid::panel::choose_bilinear_row()(actual.data() + 16, first.data(), second.data(),
            left.data(), right.data(), weight.data(), vertical, width);
        if (expected != actual) {
          std::printf("FAIL source=%u output=%u vertical=%u\n", source_width, width, vertical);
          return 1;
        }
        ++cases;
      }
    }
  }
  std::printf("NATIVE_PANEL_RESAMPLE_OK %u guarded cases\n", cases);
}
