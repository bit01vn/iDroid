# SPDX-License-Identifier: GPL-3.0-or-later
"""Native ABI correctness and full-frame comparative timing without firmware."""
import io
import ctypes
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
import tempfile
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docker"))
from idroid_web_panel.native_frame_encoder import NativeFrameEncoder
from idroid_web_panel.frame_encoder import FrameEncoder


class NativePanelEncoderTest(unittest.TestCase):
    def setUp(self):
        self.encoder = NativeFrameEncoder(str(ROOT / "build/panel-native/libidroid-panel-encoder.so"))

    def test_dimensions_color_and_ignored_alpha(self):
        for width, height in ((2, 2), (1488, 2266), (721, 1)):
            pixels = bytearray([20, 90, 150, 0]) * (width * height)
            result = self.encoder.encode(width, height, pixels)
            image = Image.open(io.BytesIO(result))
            self.assertEqual(image.size, (min(width, 720), max(1, height * 720 // width) if width > 720 else height))
            self.assertLess(max(abs(a - b) for a, b in zip(image.getpixel((0, 0)), (20, 90, 150))), 4)
            pixels[3::4] = bytes([255]) * (width * height)
            self.assertEqual(result, self.encoder.encode(width, height, pixels))

    def test_invalid_dimensions_and_lengths(self):
        for width, height, data in ((0, 1, b""), (2, 2, b"short"), (-1, 1, b""), (20000, 1, b"")):
            with self.assertRaises(ValueError):
                self.encoder.encode(width, height, data)

    def test_resampling_matches_scalar_at_edges_and_odd_widths(self):
        with tempfile.TemporaryDirectory() as temporary:
            executable = str(Path(temporary) / "resample-test")
            subprocess.run([os.environ.get("CXX_HOST", "c++"), "-std=c++20", "-O2",
                "-Wall", "-Wextra", "-Werror", str(ROOT /
                "tests/host/linux_x86/native_panel_resample_test.cpp"), "-o", executable],
                check=True, capture_output=True, text=True)
            result = subprocess.run([executable], check=True, capture_output=True, text=True)
            self.assertIn("NATIVE_PANEL_RESAMPLE_OK 240 guarded cases", result.stdout)

    def test_native_abi_rejects_invalid_input_before_reading(self):
        for width, height, length in ((2, 2, 3), (0, 1, 4), (16384, 16384, 0)):
            output = ctypes.c_void_p()
            size = ctypes.c_ulong()
            status = self.encoder.library.idroid_encode_rgba(
                ctypes.c_char_p(b"data"), length, width, height,
                ctypes.byref(output), ctypes.byref(size))
            self.assertNotEqual(status, 0)
            self.assertIsNone(output.value)
            self.assertEqual(size.value, 0)

    def test_explicit_cpp_library_integration(self):
        encoder = FrameEncoder(str(ROOT / "build/panel-native/libidroid-panel-encoder.so"))
        self.assertIsNotNone(encoder.native)
        self.assertTrue(encoder.encode(2, 2, bytearray([20, 90, 150, 255]) * 4).startswith(b"\xff\xd8"))

    def test_native_resampling_preserves_smooth_gradient(self):
        image = Image.linear_gradient("L").resize((1488, 2266)).convert("RGBA")
        result = Image.open(io.BytesIO(self.encoder.encode(1488, 2266, image.tobytes()))).convert("L")
        reference = image.convert("L").resize(result.size, Image.Resampling.BILINEAR)
        self.assertLess(sum(abs(a - b) for a, b in zip(result.tobytes(), reference.tobytes())) /
                        (result.width * result.height), 2)

    def benchmark(self):
        pixels = bytearray(Image.linear_gradient("L").resize((1488, 2266)).convert("RGBA").tobytes())
        measurements = {}
        for name, encoder in (("pillow", FrameEncoder()), ("cpp", self.encoder)):
            encoder.encode(1488, 2266, pixels)
            times = []
            for _ in range(24):
                started = time.perf_counter()
                encoder.encode(1488, 2266, pixels)
                times.append((time.perf_counter() - started) * 1000)
            measurements[name + "_median_ms"] = round(statistics.median(times), 3)
        print(json.dumps(measurements))


if __name__ == "__main__":
    if sys.argv[1:] == ["--benchmark"]:
        test = NativePanelEncoderTest()
        test.setUp()
        test.benchmark()
    else:
        unittest.main()
