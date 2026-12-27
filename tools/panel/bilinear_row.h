// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <cstdint>
#include <cstring>

#if defined(__x86_64__) && defined(__GNUC__)
#include <smmintrin.h>
#endif

namespace idroid::panel {

using BilinearRow = void (*)(uint8_t*, const uint8_t*, const uint8_t*, const unsigned*,
                            const unsigned*, const unsigned*, unsigned, unsigned);

inline void bilinear_row_scalar(uint8_t* row, const uint8_t* first, const uint8_t* second,
                                const unsigned* left, const unsigned* right,
                                const unsigned* weight, unsigned vertical, unsigned width) {
  for (unsigned x = 0; x < width; ++x) {
    for (unsigned channel = 0; channel < 3; ++channel) {
      const unsigned a = first[left[x] * 4 + channel] * (256 - weight[x]) +
                         first[right[x] * 4 + channel] * weight[x];
      const unsigned b = second[left[x] * 4 + channel] * (256 - weight[x]) +
                         second[right[x] * 4 + channel] * weight[x];
      row[x * 3 + channel] = (a * (256 - vertical) + b * vertical + 32768) >> 16;
    }
  }
}

#if defined(__x86_64__) && defined(__GNUC__)
__attribute__((target("sse4.1")))
inline void bilinear_row_sse41(uint8_t* row, const uint8_t* first, const uint8_t* second,
                               const unsigned* left, const unsigned* right,
                               const unsigned* weight, unsigned vertical, unsigned width) {
  const auto zero = _mm_setzero_si128();
  const auto vertical_weight = _mm_set1_epi32(vertical);
  const auto vertical_inverse = _mm_set1_epi32(256 - vertical);
  const auto rounding = _mm_set1_epi32(32768);
  const auto read_pixel = [](const uint8_t* data) {
    uint32_t pixel;
    std::memcpy(&pixel, data, sizeof pixel);
    const auto empty = _mm_setzero_si128();
    return _mm_unpacklo_epi16(_mm_unpacklo_epi8(_mm_cvtsi32_si128(pixel), empty), empty);
  };
  for (unsigned x = 0; x < width; ++x) {
    const auto horizontal_weight = _mm_set1_epi32(weight[x]);
    const auto horizontal_inverse = _mm_set1_epi32(256 - weight[x]);
    const auto a = _mm_add_epi32(
        _mm_mullo_epi32(read_pixel(first + left[x] * 4), horizontal_inverse),
        _mm_mullo_epi32(read_pixel(first + right[x] * 4), horizontal_weight));
    const auto b = _mm_add_epi32(
        _mm_mullo_epi32(read_pixel(second + left[x] * 4), horizontal_inverse),
        _mm_mullo_epi32(read_pixel(second + right[x] * 4), horizontal_weight));
    // All intermediates fit in 24 bits. Match the scalar rounding exactly,
    // including weights of 256, and store only RGB from the four SIMD lanes.
    auto value = _mm_srli_epi32(_mm_add_epi32(
        _mm_add_epi32(_mm_mullo_epi32(a, vertical_inverse),
                      _mm_mullo_epi32(b, vertical_weight)), rounding), 16);
    value = _mm_packus_epi16(_mm_packus_epi32(value, zero), zero);
    const uint32_t rgb = _mm_cvtsi128_si32(value);
    std::memcpy(row + x * 3, &rgb, 3);
  }
}
#endif

inline BilinearRow choose_bilinear_row() {
#if defined(__x86_64__) && defined(__GNUC__)
  if (__builtin_cpu_supports("sse4.1")) return bilinear_row_sse41;
#endif
  return bilinear_row_scalar;
}

}  // namespace idroid::panel
