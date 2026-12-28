# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for the Linux PipeWire/ALSA host audio bridge."""
import io
import socket
import struct
import threading
import unittest

from tools.linux_x86.host_audio import (
    AUDIO_MAGIC,
    HEADER_STRUCT,
    build_player_command,
    parse_audio_header,
    stream_audio_connection,
)


class _FakeStdin(io.BytesIO):
    def __init__(self, sink: bytearray):
        super().__init__()
        self._sink = sink

    def write(self, b):
        self._sink.extend(b)
        return super().write(b)


class _FakePlayer:
    def __init__(self):
        self.written = bytearray()
        self.stdin = _FakeStdin(self.written)
        self.terminated = False

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.terminated = True


class HostAudioTest(unittest.TestCase):
    def test_parses_valid_idau_header(self):
        header = HEADER_STRUCT.pack(AUDIO_MAGIC, 48000, 2, 16)
        self.assertEqual(parse_audio_header(header), (48000, 2, 16))

    def test_rejects_invalid_headers(self):
        with self.assertRaises(ValueError):
            parse_audio_header(b"short")
        with self.assertRaises(ValueError):
            parse_audio_header(HEADER_STRUCT.pack(0x12345678, 48000, 2, 16))
        with self.assertRaises(ValueError):
            parse_audio_header(HEADER_STRUCT.pack(AUDIO_MAGIC, 0, 2, 16))
        with self.assertRaises(ValueError):
            parse_audio_header(HEADER_STRUCT.pack(AUDIO_MAGIC, 48000, 0, 16))
        with self.assertRaises(ValueError):
            parse_audio_header(HEADER_STRUCT.pack(AUDIO_MAGIC, 48000, 2, 8))

    def test_prefers_pw_play_and_falls_back_to_aplay(self):
        cmd_pw = build_player_command(
            48000, 2, 16, which=lambda name: f"/usr/bin/{name}" if name in ("pw-play", "aplay") else None
        )
        self.assertEqual(
            cmd_pw,
            ["/usr/bin/pw-play", "--rate", "48000", "--channels", "2", "--format", "s16", "-"],
        )

        cmd_alsa = build_player_command(
            44100, 2, 16, which=lambda name: "/usr/bin/aplay" if name == "aplay" else None
        )
        self.assertEqual(
            cmd_alsa,
            ["/usr/bin/aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", "44100", "-c", "2", "-"],
        )

        self.assertIsNone(build_player_command(48000, 2, 16, which=lambda _: None))

    def test_streams_pcm_frames_to_player_stdin(self):
        server, client = socket.socketpair()
        payload = b"\x01\x02\x03\x04" * 64
        captured = {}

        def fake_popen(cmd, **kwargs):
            player = _FakePlayer()
            captured["cmd"] = cmd
            captured["player"] = player
            return player

        def sender():
            client.sendall(HEADER_STRUCT.pack(AUDIO_MAGIC, 48000, 2, 16))
            client.sendall(payload)
            client.close()

        thread = threading.Thread(target=sender, daemon=True)
        thread.start()
        try:
            stream_audio_connection(
                server,
                which=lambda name: "/usr/bin/pw-play" if name == "pw-play" else None,
                popen=fake_popen,
            )
        finally:
            server.close()
            thread.join(timeout=2)

        self.assertEqual(captured["cmd"][0], "/usr/bin/pw-play")
        self.assertTrue(captured["player"].terminated)
        self.assertEqual(bytes(captured["player"].written), payload)


if __name__ == "__main__":
    unittest.main()
