# SPDX-License-Identifier: GPL-3.0-or-later
"""Encode the panel's RGBA frames without an intermediate full-size RGBA image."""
import io
import os

from PIL import Image
from .native_frame_encoder import NativeFrameEncoder


class FrameEncoder:
    def __init__(self, native_library: str | None = None):
        library = native_library or os.environ.get("IDROID_PANEL_NATIVE_ENCODER")
        self.native = NativeFrameEncoder(library) if library else None

    @property
    def backend(self) -> str:
        return "cpp" if self.native is not None else "pillow"

    def encode(self, width: int, height: int, pixels: bytes | bytearray) -> bytes:
        if self.native is not None:
            return self.native.encode(width, height, pixels)
        # RGBX drops alpha exactly as RGBA.convert('RGB') does. The panel
        # already supplies display colors, so alpha must not be composited.
        image = Image.frombytes("RGB", (width, height), pixels, "raw", "RGBX")
        if width > 720:
            image = image.resize((720, max(1, int(height * 720 / width))),
                                 Image.Resampling.BILINEAR)
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=82)
        return output.getvalue()
