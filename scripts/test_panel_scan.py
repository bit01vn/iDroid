#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the production ARM64 panel scan on synthetic framebuffer images."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PanelScanTest(unittest.TestCase):
    def test_repeated_pixel_changes_are_not_cancelled(self):
        source = (ROOT / "kernel/hostlink.cpp").read_text()
        start = source.index("uint64_t scan(std::vector<uint8_t>*")
        end = source.index("// Warm backboardd", start)
        harness = r"""// SPDX-License-Identifier: GPL-3.0-or-later
#include <arm_neon.h>
#include <array>
#include <atomic>
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <vector>
struct Picture {
  const uint8_t* pixels;
  uint32_t width, height;
  uint64_t bytes_per_row;
  bool rgba16f;
  bool bgr10xr = false;
};
static std::vector<uint8_t> pixels(64);
static uint32_t frame_width = 16, frame_height = 1;
static uint64_t stride = 64;
static bool lock_picture(Picture* p) { *p = {pixels.data(), frame_width, frame_height, stride, false}; return true; }
static void unlock_picture() {}
std::atomic<bool (*)(Picture*)> g_scanout_lock{lock_picture};
std::atomic<void (*)()> g_scanout_unlock{unlock_picture};
"""
        checks = r"""
int main() {
  std::vector<uint8_t> first, second;
  uint32_t w, h;
  memset(pixels.data(), 0, pixels.size());
  auto hash1 = scan(&first, &w, &h);
  auto stable = scan(&second, &w, &h);
  if (hash1 != stable || first != second) return 2;
  for (unsigned i = 0; i < pixels.size(); i += 4) pixels[i] = 255;
  auto hash2 = scan(&second, &w, &h);
  if (first == second || hash1 == hash2) {
    puts("PANEL_SCAN_CHANGED_FRAME_SUPPRESSED");
    return 1;
  }
  if (w != 16 || h != 1 || second[2] != 255 || second[3] != 255) return 3;
  auto unchanged = scan(&first, &w, &h);
  if (unchanged != hash2 || first != second) return 4;
  // A repeated, nonuniform pattern must also retain its two changed halves.
  for (unsigned i = 0; i < pixels.size(); ++i) pixels[i] = i % 32;
  auto patterned = scan(&first, &w, &h);
  for (unsigned i = 0; i < pixels.size(); i += 4) pixels[i] ^= 0x80;
  auto changed = scan(&second, &w, &h);
  if (first == second || patterned == changed) return 5;
  // Exercise every vector lane, scalar tails, row padding and ignored alpha.
  for (uint32_t width : {1u, 15u, 16u, 17u, 31u, 32u, 33u, 1488u}) {
    frame_width = width; frame_height = 3; stride = width * 4 + 12;
    pixels.resize(stride * frame_height);
    for (size_t i = 0; i < pixels.size(); ++i) pixels[i] = (i * 37 + i / 7) % 256;
    scan(&first, &w, &h);
    if (w != width || h != frame_height || first.size() != width * frame_height * 4)
      return 6;
    for (uint32_t y = 0; y < h; ++y) {
      for (uint32_t x = 0; x < w; ++x) {
        const auto* input = pixels.data() + y * stride + x * 4;
        const auto* output = first.data() + (y * w + x) * 4;
        if (output[0] != input[2] || output[1] != input[1] ||
            output[2] != input[0] || output[3] != 255) return 7;
      }
    }
  }
  puts("PANEL_SCAN_OK");
}
"""
        with tempfile.TemporaryDirectory() as directory:
            program = Path(directory) / "scan.cpp"
            binary = Path(directory) / "scan"
            program.write_text(harness + source[start:end] + checks)
            subprocess.run([os.environ.get("AARCH64_CXX", "aarch64-linux-gnu-g++"),
                            "-std=c++20", "-O2", "-static", "-Wall", "-Wextra",
                            "-Werror", str(program), "-o", str(binary)], check=True)
            translator = os.environ.get("IDROID_QEMU_AARCH64", str(
                ROOT / "build/host-kernel-tools/qemu-user-build/qemu-aarch64"))
            result = subprocess.run([translator, str(binary)], capture_output=True,
                                    text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
