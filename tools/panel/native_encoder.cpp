// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <cmath>
#include <csetjmp>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <jpeglib.h>

namespace {
struct JpegError {
  jpeg_error_mgr manager;
  std::jmp_buf recovery;
};

void jpeg_failure(j_common_ptr state) {
  auto* error = reinterpret_cast<JpegError*>(state->err);
  std::longjmp(error->recovery, 1);
}
}  // namespace

extern "C" int idroid_encode_rgba(const uint8_t* pixels, size_t length,
                                 unsigned width, unsigned height,
                                 uint8_t** output, unsigned long* output_length) {
  if (!output || !output_length) return 1;
  *output = nullptr;
  *output_length = 0;
  if (!pixels || !width || !height || width > 16384 || height > 16384 ||
      static_cast<uint64_t>(width) * height * 4 > (64ull << 20) ||
      length != static_cast<uint64_t>(width) * height * 4) return 1;
  const unsigned target_width = width < 720 ? width : 720;
  const unsigned target_height = width > 720 ?
      std::max(1u, static_cast<unsigned>(static_cast<uint64_t>(height) * 720 / width)) : height;
  if (target_height > JPEG_MAX_DIMENSION) return 1;
  std::array<uint8_t, 720 * 3> row{};
  std::array<unsigned, 720> left{}, right{}, weight{};
  for (unsigned x = 0; x < target_width; ++x) {
    const double position = std::clamp((x + 0.5) * width / target_width - 0.5, 0.0,
                                        static_cast<double>(width - 1));
    left[x] = static_cast<unsigned>(position);
    right[x] = std::min(left[x] + 1, width - 1);
    weight[x] = static_cast<unsigned>((position - left[x]) * 256 + 0.5);
  }
  // Keep libjpeg's setjmp boundary separate from the resampling configuration.
  auto compress = [&]() -> int {
    jpeg_compress_struct state{};
    JpegError error{};
    state.err = jpeg_std_error(&error.manager);
    error.manager.error_exit = jpeg_failure;
    if (setjmp(error.recovery)) {
      jpeg_destroy_compress(&state);
      std::free(*output);
      *output = nullptr;
      *output_length = 0;
      return 2;
    }
    jpeg_create_compress(&state);
    jpeg_mem_dest(&state, output, output_length);
    state.image_width = width < 720 ? width : 720;
    state.image_height = target_height;
    state.input_components = 3;
    state.in_color_space = JCS_RGB;
    jpeg_set_defaults(&state);
    jpeg_set_quality(&state, 82, TRUE);
    jpeg_start_compress(&state, TRUE);
    while (state.next_scanline < target_height) {
      const double position = std::clamp((state.next_scanline + 0.5) * height / target_height - 0.5,
                                         0.0, static_cast<double>(height - 1));
      const unsigned top = static_cast<unsigned>(position);
      const unsigned bottom = std::min(top + 1, height - 1);
      const unsigned vertical = static_cast<unsigned>((position - top) * 256 + 0.5);
      const auto* first = pixels + static_cast<size_t>(top) * width * 4;
      const auto* second = pixels + static_cast<size_t>(bottom) * width * 4;
      for (unsigned x = 0; x < state.image_width; ++x) {
        for (unsigned channel = 0; channel < 3; ++channel) {
          const unsigned a = first[left[x] * 4 + channel] * (256 - weight[x]) +
                             first[right[x] * 4 + channel] * weight[x];
          const unsigned b = second[left[x] * 4 + channel] * (256 - weight[x]) +
                             second[right[x] * 4 + channel] * weight[x];
          row[x * 3 + channel] = (a * (256 - vertical) + b * vertical + 32768) >> 16;
        }
      }
      JSAMPROW scanline = row.data();
      jpeg_write_scanlines(&state, &scanline, 1);
    }
    jpeg_finish_compress(&state);
    jpeg_destroy_compress(&state);
    return 0;
  };
  return compress();
}

extern "C" void idroid_release_jpeg(uint8_t* pixels) { std::free(pixels); }
