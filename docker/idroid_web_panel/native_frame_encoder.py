# SPDX-License-Identifier: GPL-3.0-or-later
"""Own the native encoder ABI and release each JPEG allocation exactly once."""
import ctypes


class NativeFrameEncoder:
    def __init__(self, library_path: str):
        self.library = ctypes.CDLL(library_path)
        self.library.idroid_encode_rgba.argtypes = [
            ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint, ctypes.c_uint,
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_ulong)]
        self.library.idroid_encode_rgba.restype = ctypes.c_int
        self.library.idroid_release_jpeg.argtypes = [ctypes.c_void_p]
        self.library.idroid_release_jpeg.restype = None

    def encode(self, width: int, height: int, pixels: bytes | bytearray) -> bytes:
        if not 0 < width <= 16384 or not 0 < height <= 16384:
            raise ValueError("invalid native frame dimensions")
        if len(pixels) != width * height * 4 or len(pixels) > 64 << 20:
            raise ValueError("invalid native RGBA payload size")
        buffer = ((ctypes.c_ubyte * len(pixels)).from_buffer(pixels)
                  if isinstance(pixels, bytearray) else ctypes.c_char_p(pixels))
        output = ctypes.c_void_p()
        length = ctypes.c_ulong()
        result = self.library.idroid_encode_rgba(buffer, len(pixels), width, height,
                                                 ctypes.byref(output), ctypes.byref(length))
        try:
            if result or not output.value:
                raise ValueError(f"native JPEG encoding failed ({result})")
            return ctypes.string_at(output, length.value)
        finally:
            if output.value:
                self.library.idroid_release_jpeg(output)
