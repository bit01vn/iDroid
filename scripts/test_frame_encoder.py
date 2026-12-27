# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify and benchmark compatibility with the former panel encoder."""
import io
import json
from pathlib import Path
import statistics
import sys
import time
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "docker"))
from idroid_web_panel.frame_encoder import FrameEncoder


class FrameEncoderTest(unittest.TestCase):
    @staticmethod
    def previous_encoder(width, height, pixels):
        image = Image.frombytes("RGBA", (width, height), pixels).convert("RGB")
        if width > 720:
            image = image.resize((720, max(1, int(height * 720 / width))),
                                 Image.Resampling.BILINEAR)
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=82)
        return output.getvalue()

    def test_exact_jpeg_compatibility_with_ignored_alpha_and_scaling(self):
        for width, height in ((2, 2), (720, 11), (1488, 2266), (721, 1)):
            with self.subTest(width=width, height=height):
                pixels = (bytes(range(256)) * ((width * height * 4 + 255) // 256))[:width * height * 4]
                self.assertEqual(FrameEncoder().encode(width, height, pixels),
                                 self.previous_encoder(width, height, pixels))

    @classmethod
    def benchmark(cls):
        width, height = 1488, 2266
        pixels = (bytes(range(256)) * ((width * height + 63) // 64))[:width * height * 4]
        results = {}
        for name, encoder in (("previous", cls.previous_encoder),
                              ("direct_rgb", FrameEncoder().encode)):
            encoder(width, height, pixels)
            durations = []
            for _ in range(24):
                started = time.perf_counter()
                encoder(width, height, pixels)
                durations.append((time.perf_counter() - started) * 1000)
            results[name + "_median_ms"] = round(statistics.median(durations), 3)
        print(json.dumps(results))


if __name__ == "__main__":
    if sys.argv[1:] == ["--benchmark"]:
        FrameEncoderTest.benchmark()
    else:
        unittest.main()
